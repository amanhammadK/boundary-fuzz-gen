# test-generator-workflow

Automated test generation from source code using AI

## Quick Start

```bash
npm install
cp .env.example .env
# Edit .env with your credentials
npm run dev
```

## Environment Variables

| Variable | Required |
|----------|----------|
| `OPENAI_API_KEY` | Required |

Copy `.env.example` to `.env` and fill in values.


## Tools

- **generate_tests** — Generate tests for a source file
- **run_tests** — Execute generated tests

## Docker

```bash
docker build -t test-generator-workflow .
docker run -p 8080:8080 --env-file .env test-generator-workflow
```

## Health Check

```bash
curl http://localhost:8080/health
```

## API

Connect via MCP protocol:
- **SSE endpoint:** `http://localhost:8080/sse`
- **Message endpoint:** `http://localhost:8080/message`

## License

MIT
