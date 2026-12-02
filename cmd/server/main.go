// Local web application; the desktop entry point is kept separately.
package main

import (
	"flag"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"

	webapp "teams/internal/webapp"
)

func main() {
	addr := flag.String("addr", "127.0.0.1:8080", "listen address (no authentication: use a trusted network only)")
	python := flag.String("python", "python", "Python executable (prefer the virtual environment path)")
	worker := flag.String("worker", "solver/worker.py", "path to the Python worker")
	hosts := flag.String("hosts", "localhost,127.0.0.1,::1", "comma-separated permitted Host names/IPs (DNS rebinding protection)")
	flag.Parse()
	path, err := filepath.Abs(*worker)
	if err != nil {
		log.Fatal(err)
	}
	if _, err := os.Stat(path); err != nil {
		log.Fatal("Worker not found; run from repository root or pass -worker: ", err)
	}
	handler := webapp.RestrictHosts(webapp.New(*python, path), strings.Split(*hosts, ","))
	server := &http.Server{Addr: *addr, Handler: handler, ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout: 10 * time.Second, WriteTimeout: 30 * time.Second, IdleTimeout: 60 * time.Second, MaxHeaderBytes: 16 << 10}
	log.Printf("Teams: http://%s (local/trusted use only)", *addr)
	log.Fatal(server.ListenAndServe())
}
