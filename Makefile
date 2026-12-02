# Сборка настольного приложения «Балансировщик команд».
#
# Windows:  mingw32-make          (или make, если установлен GNU make)
# Linux/macOS: make
#
# Нужны Go 1.24+ и C-компилятор (gcc / MinGW-w64): Fyne использует CGO.

APP      := Teams
BUILD    := build
DATA     := programmers.json
RES      := internal/resources

export CGO_ENABLED := 1

ifeq ($(OS),Windows_NT)
  SHELL    := cmd.exe
  EXE      := $(BUILD)/$(APP).exe
  # -H=windowsgui — без чёрного окна консоли при запуске
  LDFLAGS  := -s -w -H=windowsgui
  COPYDATA := copy /Y internal\resources\$(DATA) $(BUILD)\$(DATA) >NUL && xcopy /E /I /Y /Q internal\resources\examples $(BUILD)\examples >NUL
  CLEAN    := if exist $(BUILD) rmdir /S /Q $(BUILD)
else
  EXE      := $(BUILD)/$(APP)
  LDFLAGS  := -s -w
  COPYDATA := cp $(RES)/$(DATA) $(BUILD)/$(DATA) && cp -r $(RES)/examples $(BUILD)/
  CLEAN    := rm -rf $(BUILD)
endif

.PHONY: all build run test vet clean help web web-build web-test

all: build

## build — собрать приложение в build/ (рядом кладутся programmers.json и examples/)
build:
	go build -trimpath -ldflags "$(LDFLAGS)" -o $(EXE) .
	$(COPYDATA)
	@echo Готово: $(EXE)

## run — собрать и запустить
run: build
	cd $(BUILD) && $(if $(filter Windows_NT,$(OS)),$(APP).exe,./$(APP))

## test — запустить тесты алгоритма
test:
	go test ./...

## vet — статический анализ
vet:
	go vet ./...

## clean — удалить build/
clean:
	$(CLEAN)

help:
	@echo Цели: build (по умолчанию), run, test, vet, clean

# PYTHON can point to .venv/Scripts/python.exe (Windows) or .venv/bin/python.
PYTHON ?= python

web:
	go run ./cmd/server -python "$(PYTHON)"

web-build:
	go build -trimpath -o $(BUILD)/Teams-web$(if $(filter Windows_NT,$(OS)),.exe,) ./cmd/server

web-test:
	go test ./internal/balance ./internal/webapp ./cmd/server
	$(PYTHON) -m unittest solver.test_engine -v
	node --test tests/frontend.test.cjs
