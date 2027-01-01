package websocket

import (
	"bufio"
	"crypto/sha1"
	"encoding/base64"
	"fmt"
	"net"
	"net/http"
	"sync/atomic"
	"testing"
	"time"

	gorillaws "github.com/gorilla/websocket"
)

type observedWriteConn struct {
	net.Conn
	observe atomic.Bool
	started chan struct{}
}

func (c *observedWriteConn) Write(p []byte) (int, error) {
	if c.observe.Load() {
		select {
		case c.started <- struct{}{}:
		default:
		}
	}
	return c.Conn.Write(p)
}

func TestBlockedStreamWriteDoesNotBlockEnqueueOrClose(t *testing.T) {
	local, peer := net.Pipe()
	t.Cleanup(func() { local.Close(); peer.Close() })
	transport := &observedWriteConn{Conn: local, started: make(chan struct{}, 1)}
	handshakeErr := make(chan error, 1)
	go func() {
		req, err := http.ReadRequest(bufio.NewReader(peer))
		if err == nil {
			digest := sha1.Sum([]byte(req.Header.Get("Sec-WebSocket-Key") + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"))
			_, err = fmt.Fprintf(peer, "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: %s\r\n\r\n", base64.StdEncoding.EncodeToString(digest[:]))
		}
		handshakeErr <- err
	}()
	dialer := gorillaws.Dialer{NetDial: func(string, string) (net.Conn, error) { return transport, nil }, HandshakeTimeout: time.Second}
	conn, _, err := dialer.Dial("ws://example.test/stream", nil)
	if err != nil {
		t.Fatal(err)
	}
	if err := <-handshakeErr; err != nil {
		t.Fatal(err)
	}
	// The peer stops reading after the handshake, so every data write blocks.
	transport.observe.Store(true)
	m := NewWebSocketManager(nil)
	client := &streamClient{kind: marketStream, conn: conn, sendCh: make(chan []byte, 2), doneCh: make(chan struct{})}
	writeDone := make(chan struct{})
	go func() { m.writeRawClientMessage(client, []byte(`{"type":"fixture"}`)); close(writeDone) }()
	select {
	case <-transport.started:
	case <-time.After(time.Second):
		t.Fatal("writer did not reach the blocked transport")
	}
	controlDone := make(chan struct{})
	go func() {
		m.sendRawToClient(client, []byte(`{"type":"next"}`))
		m.closeStreamClient(client)
		close(controlDone)
	}()
	select {
	case <-controlDone:
	case <-time.After(time.Second):
		local.Close()
		t.Fatal("blocked network write held up enqueue/disconnect")
	}
	select {
	case <-writeDone:
	case <-time.After(time.Second):
		t.Fatal("closing the connection did not release the writer")
	}
}
