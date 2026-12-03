# DataFerry

DataFerry 是一个配置驱动的多数据库数据网关，提供命令行工具和 REST API，用于查询、导出、装载和浏览多个数据库中的表数据。

它的目标是把“连接多个数据库、安全地查询表、分页展示、批量导入导出”这类重复工程工作收敛到一个轻量工具里，而不绑定任何业务表结构、机构配置或内部接口。

English introduction is available at the [end of this document](#english).

## 特性

- **多数据源**：一套配置管理多个 SQLAlchemy 数据源，支持 SQLite、PostgreSQL/GaussDB、MySQL、Oracle、DB2。
- **CLI**：数据源检查、Schema/表浏览、只读 SQL 查询、CSV/JSON 导出、CSV/JSON 装载。
- **REST API**：数据源、Schema、表结构、分页/过滤查询、批量写入、条件删除、健康检查。
- **安全默认值**：API 默认只读；写入需要显式开启；表名/列名白名单；标识符校验；参数化过滤。
- **审计**：请求和写操作追加到 JSONL 审计文件，不记录请求体或凭据。
- **可扩展**：数据库驱动通过可选 extras 安装，配置使用环境变量占位符。

## 环境要求

- Python 3.10+
- 一个可连接的数据库；本地演示使用 SQLite

## 快速开始

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -e ".[dev]"

python examples/seed_demo.py
dataferry --config examples/dataferry.yml ping
dataferry --config examples/dataferry.yml tables demo
dataferry --config examples/dataferry.yml query demo \
  --sql "select id, name, city from customers order by id"
```

如果 Windows 应用控制策略阻止了生成的 `dataferry.exe`，可以用 `python -m dataferry` 代替 `dataferry`。

启动 REST API：

```bash
dataferry --config examples/dataferry.yml serve
```

打开 `http://127.0.0.1:8080/docs` 查看自动生成的 API 文档。

## 配置

```yaml
default_source: demo

server:
  host: 127.0.0.1
  port: 8080
  # api_key: ${DATAFERRY_API_KEY}
  read_only: false

audit:
  enabled: true
  path: ./logs/audit.jsonl

sources:
  demo:
    url: sqlite:///./demo.db
    writable: true
    allowed_tables: [customers, orders]

  warehouse:
    url: postgresql+psycopg://app:${DB_PASSWORD}@db.example.com:5432/warehouse
    writable: false
    pool_size: 5
    max_overflow: 10
    pool_recycle: 600
    pool_pre_ping: true
```

- `url` 使用 SQLAlchemy URL 格式。
- `${VAR}` / `${VAR:default}` 会从环境变量解析；缺少且无默认值时启动失败。
- `writable: false` 的数据源拒绝所有写入。
- `allowed_tables` 不为空时，只允许访问列表中的表。
- `server.read_only: true` 会让整个 HTTP API 只读。
- 相对 SQLite 路径和审计路径按配置文件所在目录解析。

## CLI

```text
dataferry --config dataferry.yml sources
dataferry --config dataferry.yml ping [source]
dataferry --config dataferry.yml schemas [source]
dataferry --config dataferry.yml tables [source] [--schema SCHEMA]
dataferry --config dataferry.yml schema [source] TABLE [--schema SCHEMA]
dataferry --config dataferry.yml query [source] --sql "SELECT ..." [--limit 100]
dataferry --config dataferry.yml export [source] --sql "SELECT ..." --output out.csv
dataferry --config dataferry.yml load [source] TABLE --input data.csv [--yes]
dataferry --config dataferry.yml serve [--host HOST] [--port PORT]
```

`query` 和 `export` 只接受单条 `SELECT` / `WITH` 语句，并在支持该语法的数据库上开启只读事务。

## REST API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | 健康检查，`?probe=true` 会实际探测数据库 |
| GET | `/v1/sources` | 数据源列表 |
| GET | `/v1/sources/{source}/schemas` | Schema 列表 |
| GET | `/v1/sources/{source}/tables` | 表/视图列表 |
| GET | `/v1/sources/{source}/tables/{table}` | 表结构 |
| GET | `/v1/sources/{source}/tables/{table}/rows` | 分页查询 |
| POST | `/v1/sources/{source}/tables/{table}/rows` | 批量写入 |
| DELETE | `/v1/sources/{source}/tables/{table}/rows` | 条件删除 |

查询参数示例：

```text
?columns=id,name&filter=city:eq:HK&filter=id:in:1,2&order=id:desc&limit=50&offset=0
```

支持的过滤操作：`eq`、`ne`、`gt`、`gte`、`lt`、`lte`、`like`、`in`、`isnull`、`notnull`。

如果配置了 `server.api_key`，所有 `/v1` 接口都需要请求头：

```text
X-API-Key: your-key
```

写入示例：

```json
{
  "rows": [
    {"id": 10, "name": "Alice", "city": "HK"}
  ]
}
```

删除必须提供至少一个过滤条件：

```json
{
  "filters": {"id": 10}
}
```

## 数据库驱动

默认只安装 SQLite 驱动。按需安装 extras：

```bash
pip install -e ".[postgres]"   # PostgreSQL / GaussDB（PostgreSQL 协议）
pip install -e ".[mysql]"
pip install -e ".[oracle]"
pip install -e ".[db2]"
```

GaussDB 也可以使用其官方 SQLAlchemy/ODBC 方言；DataFerry 只依赖 SQLAlchemy URL 和驱动。

## 安全说明

- API 默认 `read_only: true`，写入必须同时满足 `server.read_only: false` 和 `source.writable: true`。
- 表名、列名、Schema 名都经过标识符校验；API 不接受任意 SQL。
- 过滤条件通过 SQLAlchemy 表达式和绑定参数构造，不拼接用户输入。
- 审计文件只记录请求路径、状态、耗时、操作类型和影响行数，不记录请求体。
- 配置文件中的密码请使用环境变量占位符，不要提交真实凭据。

## 项目结构

```text
src/dataferry
├── config.py           YAML 配置与占位符
├── security.py         标识符、白名单、只读 SQL 校验
├── audit.py            JSONL 审计
├── db/
│   ├── registry.py     引擎与表反射
│   ├── introspect.py   Schema/表结构
│   └── query.py        查询、导出、装载
├── api/
│   ├── app.py          FastAPI 工厂
│   └── routes.py       REST 路由
└── cli.py              Typer CLI
```

更细的设计说明见 [docs/architecture.md](docs/architecture.md)。

## 测试

```bash
pytest
ruff check .
```

## Roadmap

- [x] 多数据源、Schema/表浏览、查询、导出、装载
- [x] REST API、API Key、只读默认值、JSONL 审计
- [ ] PostgreSQL/GaussDB 原生 COPY 快速装载
- [ ] 可选的 Kafka 审计发布器
- [ ] Docker Compose 演示环境

## License

[Apache License 2.0](LICENSE)

---

## English

DataFerry is a configuration-driven multi-database data gateway with a CLI and REST API. It provides:

- one YAML configuration for multiple SQLAlchemy data sources;
- schema/table introspection, paginated and filtered table queries;
- CSV/JSON export and load;
- optional API key authentication and JSONL audit logs;
- read-only defaults, table allow-lists and parameterized filters.

Quick start:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python examples/seed_demo.py
dataferry --config examples/dataferry.yml serve
```

The API documentation is served at `/docs`. Business schemas, internal endpoints and credentials are intentionally not included.
