# ---- frontend build ----
FROM node:22-alpine AS web
WORKDIR /src
COPY web/package.json web/package-lock.json ./web/
RUN cd web && npm ci
COPY web ./web
COPY scripts ./scripts
RUN cd web && npm run build

# ---- go build ----
FROM golang:1.26 AS go
WORKDIR /src
COPY go.mod go.sum ./
COPY vendor ./vendor
COPY cmd ./cmd
COPY internal ./internal
COPY pkg ./pkg
RUN CGO_ENABLED=0 go build -mod=vendor -trimpath -ldflags="-s -w" -o /out/server ./cmd/server

# ---- runtime ----
FROM alpine:3.20
RUN apk add --no-cache ca-certificates tzdata
WORKDIR /app
COPY --from=go /out/server ./server
COPY --from=web /src/web ./web
RUN mkdir -p data
COPY data/candle-snapshot.json.gz ./data/candle-snapshot.json.gz
ENV PEZ_BIND_ADDR=0.0.0.0
EXPOSE 5000
CMD ["./server"]
