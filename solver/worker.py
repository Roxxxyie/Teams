"""Single JSON request on stdin, single JSON response on stdout."""
import json
import sys
from engine import ValidationError, solve


def main():
    try:
        request = json.loads(sys.stdin.buffer.read(2_000_001).decode("utf-8"))
        result = solve(request)
    except (ValidationError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        result = {"status": "INVALID", "message": str(exc)}
    except Exception:
        # Do not leak personal data or environment paths in responses/logs.
        result = {"status": "ERROR", "message": "Внутренняя ошибка расчётного ядра"}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    main()
