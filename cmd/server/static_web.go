package main

// Static web root resolution and filtered static/precompressed serving.

import (
	"github.com/gin-gonic/gin"
	"hyperliquid-go/internal/middleware"
	"mime"
	"net/http"
	"os"
	"path"
	"path/filepath"
	"strconv"
	"strings"
)

func init() {
	_ = mime.AddExtensionType(".woff2", "font/woff2")
	_ = mime.AddExtensionType(".woff", "font/woff")
	_ = mime.AddExtensionType(".ttf", "font/ttf")
}

func fileExists(p string) bool {
	st, err := os.Stat(p)
	return err == nil && !st.IsDir()
}

func resolveWebDir() string {
	for _, p := range []string{"web", filepath.Clean("../web")} {
		st, err := os.Stat(filepath.Join(p, "index.html"))
		if err == nil && !st.IsDir() {
			return p
		}
	}
	return "web"
}

func registerFilteredStatic(r gin.IRoutes, routePrefix, root string, allowedExts map[string]struct{}) {
	handler := func(c *gin.Context) {
		rel := strings.TrimPrefix(path.Clean("/"+c.Param("filepath")), "/")
		if rel == "" || rel == "." || isBlockedStaticPath(rel, allowedExts) {
			c.Status(http.StatusNotFound)
			return
		}

		rootClean := filepath.Clean(root)
		fullPath := filepath.Join(rootClean, filepath.FromSlash(rel))
		if fullPath != rootClean && !strings.HasPrefix(fullPath, rootClean+string(os.PathSeparator)) {
			c.Status(http.StatusNotFound)
			return
		}

		st, err := os.Stat(fullPath)
		if err != nil || st.IsDir() {
			c.Status(http.StatusNotFound)
			return
		}

		servePrecompressedFile(c, fullPath)
	}

	r.GET(routePrefix+"/*filepath", handler)
	r.HEAD(routePrefix+"/*filepath", handler)
}

func servePrecompressedFile(c *gin.Context, originalPath string) {
	selectedPath := originalPath
	encoding := ""
	acceptEncoding := c.GetHeader("Accept-Encoding")
	qualities := encodingQualities(acceptEncoding)
	best := 0.0
	for _, candidate := range []struct{ name, suffix string }{{"br", ".br"}, {"gzip", ".gz"}, {"identity", ""}} {
		q := qualities(candidate.name)
		if q > best && fileExists(originalPath+candidate.suffix) {
			best = q
			selectedPath = originalPath + candidate.suffix
			encoding = candidate.name
		}
	}
	middleware.AddVary(c.Writer.Header(), "Accept-Encoding")
	if best == 0 {
		c.Status(http.StatusNotAcceptable)
		return
	}

	if contentType := mime.TypeByExtension(strings.ToLower(filepath.Ext(originalPath))); contentType != "" {
		c.Header("Content-Type", contentType)
	}
	if encoding != "" && encoding != "identity" {
		c.Header("Content-Encoding", encoding)
	}
	c.File(selectedPath)
}

func encodingQualities(header string) func(string) float64 {
	values := map[string]float64{}
	for _, item := range strings.Split(header, ",") {
		parts := strings.Split(item, ";")
		token := strings.ToLower(strings.TrimSpace(parts[0]))
		if token == "" {
			continue
		}
		q := 1.0
		for _, param := range parts[1:] {
			name, value, ok := strings.Cut(strings.TrimSpace(param), "=")
			if ok && strings.EqualFold(strings.TrimSpace(name), "q") {
				parsed, err := strconv.ParseFloat(strings.TrimSpace(value), 64)
				if err != nil || !(parsed >= 0 && parsed <= 1) {
					q = 0
				} else {
					q = parsed
				}
			}
		}
		values[token] = q
	}
	return func(token string) float64 {
		if q, ok := values[token]; ok {
			return q
		}
		if token == "identity" {
			if q, ok := values["*"]; ok && q == 0 {
				return 0
			}
			return 1
		}
		return values["*"]
	}
}

func isBlockedStaticPath(rel string, allowedExts map[string]struct{}) bool {
	rel = filepath.ToSlash(rel)
	base := path.Base(rel)
	ext := strings.ToLower(path.Ext(base))

	if _, ok := allowedExts[ext]; !ok {
		return true
	}
	if strings.Contains(rel, "/__tests__/") || strings.HasPrefix(rel, "__tests__/") {
		return true
	}
	if strings.Contains(rel, "/test-utils/") || strings.HasPrefix(rel, "test-utils/") {
		return true
	}
	if strings.HasSuffix(rel, ".test.js") || strings.HasSuffix(rel, ".spec.js") || strings.HasSuffix(rel, ".map") {
		return true
	}
	switch base {
	case "package.json", "package-lock.json", "vitest.config.js", "vitest.config.mjs":
		return true
	}
	return false
}
