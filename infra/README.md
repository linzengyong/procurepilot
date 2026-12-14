# Infra (M1/M6)

Docker Compose 编排：API、frontend、fixture、MySQL、Redis、Chroma。

M1a 已提供 `infra/docker-compose.yml`：

```bash
docker compose -f infra/docker-compose.yml up --build   # MySQL 8.4 + fixture(:8100)
docker compose -f infra/docker-compose.yml --profile m1b up redis   # M1b 占位
docker compose -f infra/docker-compose.yml --profile m4 up chroma   # M4 占位
```

- 默认只启动 `mysql`（healthcheck + `mysql_data` volume）与 `fixture`（`fixture/Dockerfile`，非 root，`:8100`）。
- Redis/Chroma 放在可选 profile（`m1b` / `m4`），默认不启动。
- 所有密钥/口令均为占位符，通过环境变量或 `.env` 覆盖，不要提交真实值。
- 详见 `fixture/README.md`。
