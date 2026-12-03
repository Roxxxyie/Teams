package webapp

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func request(h http.Handler, method, path, body string) *httptest.ResponseRecorder {
	r := httptest.NewRequest(method, path, strings.NewReader(body))
	r.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	return w
}

func TestStaticAndSecurity(t *testing.T) {
	h := newHandler(nil)
	for _, path := range []string{"/", "/app.js", "/styles.css", "/api/health"} {
		w := request(h, "GET", path, "")
		if w.Code != 200 || w.Header().Get("Content-Security-Policy") == "" {
			t.Fatalf("%s: %d", path, w.Code)
		}
	}
	r := httptest.NewRequest("POST", "/api/solve", strings.NewReader("{}"))
	r.Header.Set("Content-Type", "application/json")
	r.Header.Set("Origin", "https://evil.example")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != 403 {
		t.Fatalf("origin: %d", w.Code)
	}
	r = httptest.NewRequest("POST", "/api/solve", strings.NewReader("{}"))
	w = httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != 415 {
		t.Fatalf("content type: %d", w.Code)
	}
}

func TestAllowedHosts(t *testing.T) {
	h := RestrictHosts(newHandler(nil), []string{"localhost", "127.0.0.1", "::1"})
	for _, tc := range []struct {
		host string
		code int
	}{
		{"localhost:8080", 200}, {"127.0.0.1:8080", 200}, {"[::1]:8080", 200}, {"rebind.example:8080", 403},
	} {
		r := httptest.NewRequest("GET", "/api/health", nil)
		r.Host = tc.host
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		if w.Code != tc.code {
			t.Fatalf("host %s: %d", tc.host, w.Code)
		}
	}
}

func TestSolveResponses(t *testing.T) {
	for _, tc := range []struct {
		output string
		err    error
		code   int
	}{
		{`{"status":"OPTIMAL","teams":[]}`, nil, 200},
		{`{"status":"INFEASIBLE"}`, nil, 200},
		{`{"status":"INVALID","message":"bad"}`, nil, 400},
		{`{"status":"ERROR"}`, nil, 500},
		{`not json`, nil, 502},
		{"", fmt.Errorf("unavailable"), 503},
	} {
		h := newHandler(func(ctx context.Context, data []byte) ([]byte, error) { return []byte(tc.output), tc.err })
		w := request(h, "POST", "/api/solve", `{}`)
		if w.Code != tc.code {
			t.Fatalf("%s: %d want %d", tc.output, w.Code, tc.code)
		}
	}
}

func TestLimitsAndCancellation(t *testing.T) {
	h := newHandler(func(ctx context.Context, data []byte) ([]byte, error) { <-ctx.Done(); return nil, ctx.Err() })
	if w := request(h, "POST", "/api/solve", strings.Repeat("x", 2_000_001)); w.Code != 413 {
		t.Fatalf("limit: %d", w.Code)
	}
	if w := request(h, "POST", "/api/solve", "{"); w.Code != 400 {
		t.Fatalf("JSON: %d", w.Code)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	r := httptest.NewRequest("POST", "/api/solve", strings.NewReader("{}")).WithContext(ctx)
	r.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != 504 {
		t.Fatalf("cancel: %d", w.Code)
	}
}

func TestConcurrencyLimit(t *testing.T) {
	started, release, done := make(chan bool, 2), make(chan bool), make(chan bool, 2)
	h := newHandler(func(ctx context.Context, data []byte) ([]byte, error) {
		started <- true
		<-release
		return []byte(`{"status":"OPTIMAL"}`), nil
	})
	for i := 0; i < 2; i++ {
		go func() { request(h, "POST", "/api/solve", "{}"); done <- true }()
	}
	<-started
	<-started
	w := request(h, "POST", "/api/solve", "{}")
	close(release)
	<-done
	<-done
	if w.Code != 429 {
		t.Fatalf("busy: %d", w.Code)
	}
}

func TestImport(t *testing.T) {
	for _, text := range []string{"id,name,points\nE1,Anna,75\nE2,Bob,0", "id\tname\tpoints\nE1\tAnna\t75", "\ufeffid;name;points\nE1;Anna;75", `{"items":[{"id":1,"name":"Anna","points":75}]}`} {
		people, err := parseImport([]byte(text))
		if err != nil || len(people) == 0 {
			t.Fatalf("import: %v", err)
		}
		body, _ := json.Marshal(map[string]string{"text": text})
		if w := request(newHandler(nil), "POST", "/api/import", string(body)); w.Code != 200 {
			t.Fatalf("HTTP import: %d %s", w.Code, w.Body.String())
		}
	}
	for _, text := range []string{"id,name,points\nE1,A,101", "id,name,points\nE1,A,1\nE1,B,2", "id,name,points\nE1,A", `{"items":[{"id":1,"points":50}]} {}`, "id,name,points\n,A,25"} {
		if _, err := parseImport([]byte(text)); err == nil {
			t.Fatalf("accepted %s", text)
		}
	}
}

// Set TEAMS_PYTHON to run the real Go -> Python -> CP-SAT integration.
func TestWorkerIntegration(t *testing.T) {
	python := os.Getenv("TEAMS_PYTHON")
	if python == "" {
		t.Skip("TEAMS_PYTHON not set")
	}
	worker, _ := filepath.Abs("../../solver/worker.py")
	h := New(python, worker)
	data := `{"participants":[{"id":"a","name":"Anna","points":75},{"id":"b","name":"Bob","points":25}],"config":{"team_count":1,"mentorship":"hard"}}`
	w := request(h, "POST", "/api/solve", data)
	if w.Code != 200 || !strings.Contains(w.Body.String(), `"status":"OPTIMAL"`) {
		t.Fatalf("worker: %d %s", w.Code, w.Body.String())
	}
}

func TestTimezoneImport(t *testing.T) {
	for _, tc := range []struct {
		text string
		zone int
	}{
		{"id,name,points\nE1,Anna,75", 4},
		{"id,name,points,timezone\nE1,Anna,75,0", 0},
		{"id,name,points,timezone\nE1,Anna,75,МСК+2", 2},
		{"id\tname\tpoints\ttimezone\nE1\tAnna\t75\t6", 6},
		{"id,name,points,timezone\nE1,Anna,75,", 4},
		{`{"items":[{"id":1,"name":"Anna","points":75}]}`, 4},
		{`{"items":[{"id":1,"name":"Anna","points":75,"timezone":0}]}`, 0},
	} {
		people, err := parseImport([]byte(tc.text))
		if err != nil || len(people) != 1 || people[0].Timezone != tc.zone {
			t.Fatalf("timezone import: %q, %v, %v", tc.text, people, err)
		}
	}
	for _, text := range []string{
		"id,name,points,timezone\nE1,Anna,75,1",
		"id,name,points,timezone\nE1,Anna,75,4.0",
		`{"items":[{"id":1,"points":75,"timezone":null}]}`,
		`{"items":[{"id":1,"points":75,"timezone":true}]}`,
		`{"items":[{"id":1,"points":75,"timezone":8}]}`,
		`{"items":[{"id":1,"points":75,"timezone":4,"point":3}]}`,
	} {
		if _, err := parseImport([]byte(text)); err == nil {
			t.Fatalf("accepted invalid timezone/field: %s", text)
		}
	}
}
