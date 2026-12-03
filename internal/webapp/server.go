package webapp

import (
	"bytes"
	"context"
	"embed"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"io"
	"io/fs"
	"net"
	"net/http"
	"net/url"
	"os/exec"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"teams/internal/balance"
)

//go:embed static/*
var assets embed.FS

// RestrictHosts prevents DNS rebinding against a local, unauthenticated service.
// Trusted-network deployments must explicitly list their IPs/domain names.
func RestrictHosts(next http.Handler, hosts []string) http.Handler {
	allowed := map[string]bool{}
	for _, host := range hosts {
		allowed[strings.ToLower(strings.TrimSpace(host))] = true
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		host := r.Host
		if h, _, err := net.SplitHostPort(host); err == nil {
			host = h
		}
		host = strings.TrimSuffix(strings.Trim(host, "[]"), ".")
		if !allowed[strings.ToLower(host)] {
			problem(w, 403, "Имя сервера не разрешено настройкой -hosts")
			return
		}
		next.ServeHTTP(w, r)
	})
}

type runner func(context.Context, []byte) ([]byte, error)

// New hosts static assets and a stateless, bounded JSON API. No participant data is persisted.
func New(python, worker string) http.Handler {
	return newHandler(func(ctx context.Context, data []byte) ([]byte, error) {
		cmd := exec.CommandContext(ctx, python, worker)
		cmd.Stdin = bytes.NewReader(data)
		var out cappedBuffer
		cmd.Stdout = &out
		// Worker diagnostics are deliberately not exposed or logged (PII).
		if err := cmd.Run(); err != nil {
			return nil, err
		}
		return out.Bytes(), nil
	})
}

type cappedBuffer struct{ bytes.Buffer }

func (b *cappedBuffer) Write(p []byte) (int, error) {
	if b.Len()+len(p) > 4<<20 {
		return 0, fmt.Errorf("worker output limit exceeded")
	}
	return b.Buffer.Write(p)
}

func respond(w http.ResponseWriter, status int, value any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(value)
}
func problem(w http.ResponseWriter, status int, message string) {
	respond(w, status, map[string]string{"status": "ERROR", "message": message})
}

func newHandler(run runner) http.Handler {
	mux := http.NewServeMux()
	slots := make(chan struct{}, 2)
	mux.HandleFunc("POST /api/solve", func(w http.ResponseWriter, r *http.Request) {
		select {
		case slots <- struct{}{}:
			defer func() { <-slots }()
		default:
			problem(w, 429, "Все расчётные слоты заняты. Повторите позже.")
			return
		}
		data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 2_000_000))
		if err != nil {
			problem(w, 413, "Запрос превышает 2 МБ")
			return
		}
		if !json.Valid(data) {
			problem(w, 400, "Некорректный JSON")
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 22*time.Second)
		defer cancel()
		out, err := run(ctx, data)
		if err != nil {
			if ctx.Err() != nil {
				problem(w, 504, "Расчёт прерван по тайм-ауту")
				return
			}
			problem(w, 503, "Расчётное ядро недоступно. Проверьте Python и установку solver/requirements.txt.")
			return
		}
		var response map[string]any
		if json.Unmarshal(out, &response) != nil || response["status"] == nil {
			problem(w, 502, "Некорректный ответ ядра")
			return
		}
		status := 200
		if response["status"] == "INVALID" {
			status = 400
		}
		if response["status"] == "ERROR" {
			status = 500
		}
		respond(w, status, response)
	})
	mux.HandleFunc("POST /api/import", func(w http.ResponseWriter, r *http.Request) {
		data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 2_000_000))
		if err != nil {
			problem(w, 413, "Файл превышает 2 МБ")
			return
		}
		var input struct {
			Text string `json:"text"`
		}
		if json.Unmarshal(data, &input) != nil {
			problem(w, 400, "Ожидается JSON с полем text")
			return
		}
		people, err := parseImport([]byte(input.Text))
		if err != nil {
			problem(w, 400, err.Error())
			return
		}
		respond(w, 200, map[string]any{"participants": people})
	})
	mux.HandleFunc("GET /api/health", func(w http.ResponseWriter, r *http.Request) {
		respond(w, 200, map[string]string{"status": "ok", "worker": "checked on calculation"})
	})
	static, _ := fs.Sub(assets, "static")
	mux.Handle("GET /", http.FileServer(http.FS(static)))
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("Referrer-Policy", "no-referrer")
		w.Header().Set("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
		if strings.HasPrefix(r.URL.Path, "/api/") && r.Method == http.MethodPost {
			origin := r.Header.Get("Origin")
			if origin != "" {
				u, err := url.Parse(origin)
				if err != nil || u.Host != r.Host || (u.Scheme != "http" && u.Scheme != "https") {
					problem(w, 403, "Запрос с другого сайта запрещён")
					return
				}
			}
			if r.Header.Get("Sec-Fetch-Site") == "cross-site" {
				problem(w, 403, "Запрос с другого сайта запрещён")
				return
			}
			if !strings.HasPrefix(r.Header.Get("Content-Type"), "application/json") {
				problem(w, 415, "Требуется Content-Type: application/json")
				return
			}
		}
		mux.ServeHTTP(w, r)
	})
}

type participant struct {
	ID       string `json:"id"`
	Name     string `json:"name"`
	Points   int    `json:"points"`
	Timezone int    `json:"timezone"`
}

func validTimezone(zone int) bool { return zone == 0 || zone == 2 || zone == 4 || zone == 6 }

func parseImport(data []byte) ([]participant, error) {
	if !utf8.Valid(data) {
		return nil, fmt.Errorf("Ожидается UTF-8. Сохраните CSV в кодировке UTF-8 или вставьте таблицу")
	}
	text := strings.TrimSpace(strings.TrimPrefix(string(data), "\xef\xbb\xbf"))
	var people []participant
	if strings.HasPrefix(text, "{") {
		if !json.Valid([]byte(text)) {
			return nil, fmt.Errorf("Ожидается один корректный JSON-объект")
		}
		// Strip the optional web-only field before the strict desktop parser.
		// Keep all other fields intact so misspellings still produce validation errors.
		var root map[string]json.RawMessage
		if err := json.Unmarshal([]byte(text), &root); err != nil {
			return nil, fmt.Errorf("Ожидается JSON-объект")
		}
		var items []map[string]json.RawMessage
		if raw, ok := root["items"]; ok {
			if err := json.Unmarshal(raw, &items); err != nil {
				return nil, fmt.Errorf("items должен быть списком участников")
			}
		}
		zones := make([]int, len(items))
		for i, item := range items {
			zones[i] = 4
			if raw, exists := item["timezone"]; exists {
				var zone *int
				if json.Unmarshal(raw, &zone) != nil || zone == nil || !validTimezone(*zone) {
					return nil, fmt.Errorf("Участник №%d: timezone должен быть 0, 2, 4 или 6", i+1)
				}
				zones[i] = *zone
				delete(item, "timezone")
			}
		}
		if _, ok := root["items"]; ok {
			root["items"], _ = json.Marshal(items)
		}
		cleaned, _ := json.Marshal(root)
		old, err := balance.Parse(cleaned)
		if err != nil {
			return nil, err
		}
		for i, p := range old {
			people = append(people, participant{ID: strconv.Itoa(p.ID), Name: p.Name, Points: p.Points, Timezone: zones[i]})
		}
	} else {
		reader := csv.NewReader(strings.NewReader(text))
		first := strings.SplitN(text, "\n", 2)[0]
		if strings.Contains(first, "\t") {
			reader.Comma = '\t'
		} else if strings.Contains(first, ";") {
			reader.Comma = ';'
		}
		records, err := reader.ReadAll()
		if err != nil {
			return nil, fmt.Errorf("CSV/TSV: %w", err)
		}
		if len(records) < 2 {
			return nil, fmt.Errorf("Нужны заголовки id,name,points и хотя бы одна строка")
		}
		columns := map[string]int{}
		for i, h := range records[0] {
			key := strings.TrimSpace(h)
			if _, exists := columns[key]; exists {
				return nil, fmt.Errorf("Повтор заголовка %s", key)
			}
			columns[key] = i
		}
		for _, key := range []string{"id", "name", "points"} {
			if _, ok := columns[key]; !ok {
				return nil, fmt.Errorf("Нет колонки %s; нужны id,name,points", key)
			}
		}
		for i, row := range records[1:] {
			points, err := strconv.Atoi(strings.TrimSpace(row[columns["points"]]))
			if err != nil {
				return nil, fmt.Errorf("Строка %d: баллы должны быть целыми", i+2)
			}
			zone := 4
			if col, exists := columns["timezone"]; exists {
				value := strings.TrimSpace(row[col])
				if value != "" {
					value = strings.TrimPrefix(strings.ToUpper(value), "МСК+")
					zone, err = strconv.Atoi(value)
					if err != nil || !validTimezone(zone) {
						return nil, fmt.Errorf("Строка %d: timezone должен быть 0, 2, 4, 6 или МСК+0/2/4/6", i+2)
					}
				}
			}
			people = append(people, participant{ID: strings.TrimSpace(row[columns["id"]]), Name: strings.TrimSpace(row[columns["name"]]), Points: points, Timezone: zone})
		}
	}
	if len(people) == 0 || len(people) > 300 {
		return nil, fmt.Errorf("Допустимо от 1 до 300 участников")
	}
	seen := map[string]bool{}
	for _, p := range people {
		if p.ID == "" || utf8.RuneCountInString(p.ID) > 100 || utf8.RuneCountInString(p.Name) > 200 || seen[p.ID] || p.Points < 0 || p.Points > 100 {
			return nil, fmt.Errorf("Некорректный участник %q: ID уникален и непустой, имя до 200 символов, баллы 0..100", p.ID)
		}
		seen[p.ID] = true
	}
	return people, nil
}
