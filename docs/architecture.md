# DataFerry 架构说明

## 1. 目标

DataFerry 把多数据库访问中重复的工程工作收敛到一个工具里：

- 用一份 YAML 管理多个数据源；
- 用统一方式查询、导出和装载数据；
- 用 CLI 做运维和批处理；
- 用 REST API 做数据浏览和受控写入；
- 默认只读、默认参数化、默认留审计。

它不绑定任何业务表结构、机构配置或内部接口。

## 2. 模块

```text
src/dataferry
├── config.py           YAML 配置、环境变量占位符、路径解析
├── errors.py           领域异常与 HTTP 状态码
├── security.py         标识符校验、表白名单、只读 SQL 校验
├── models.py           API 模型
├── audit.py            JSONL 审计
├── db/
│   ├── registry.py     SQLAlchemy 引擎注册、连接池、表反射
│   ├── introspect.py   Schema、表、列元数据
│   └── query.py        查询、过滤、分页、导入导出
├── api/
│   ├── app.py          FastAPI 工厂、异常处理、审计中间件
│   └── routes.py       REST 路由和 API Key 校验
└── cli.py              Typer 命令
```

## 3. 启动流程

### CLI

```text
dataferry --config dataferry.yml <command>
  -> load_config()
  -> DatabaseRegistry
  -> command
  -> SQLAlchemy
```

配置在命令真正执行时才加载，所以 `version` 和 `init` 不依赖配置文件。

### API

```text
create_app(config)
  -> DatabaseRegistry
  -> AuditLogger
  -> FastAPI 路由
  -> GET /health
  -> GET /v1/*
```

应用关闭时释放所有 SQLAlchemy 引擎。

## 4. 配置模型

优先级只有一层：YAML 文件 + 环境变量占位符。

- `${VAR}`：必须存在，否则启动失败。
- `${VAR:default}`：不存在时使用默认值。
- SQLite URL 和审计路径如果使用相对路径，按配置文件所在目录解析。
- `server.read_only` 控制整个 API 是否只读。
- `source.writable` 控制单个数据源是否允许写入。
- `allowed_tables` 为空表示不限制；非空时只允许访问列表中的表。

## 5. 查询与分页

表数据通过 SQLAlchemy Core 反射成 `Table` 对象：

```text
registry.table(source, table, schema)
  -> Table(... autoload_with=engine)
  -> select(columns).where(...).order_by(...).limit().offset()
```

这样分页语法由 SQLAlchemy 按数据库方言生成，而不是手写 `LIMIT`，可以同时支持 PostgreSQL、MySQL、SQLite、Oracle 和 DB2。

过滤条件由 `column:operator:value` 解析，支持：

`eq`、`ne`、`gt`、`gte`、`lt`、`lte`、`like`、`in`、`isnull`、`notnull`。

所有值都经过列类型转换后作为 SQLAlchemy 表达式参数传入，不拼接字符串。

## 6. 安全边界

- 表名、列名、Schema 名必须匹配 `[A-Za-z_][A-Za-z0-9_$]*`。
- API 不接收任意 SQL，只接受表名、列名、过滤表达式和分页参数。
- CLI 的 `query`/`export` 只接受单条 `SELECT` 或 `WITH` 语句。
- SQLite 上使用 `PRAGMA query_only`；PostgreSQL/MySQL/Oracle/GaussDB 上尝试 `SET TRANSACTION READ ONLY`。
- API Key 使用常量时间比较。
- 审计只记录元数据，不记录请求体、SQL 参数或凭据。

## 7. 写入与导入

- POST 批量写入使用 SQLAlchemy `insert()`，在一次事务中提交。
- DELETE 必须提供至少一个过滤条件，避免误删全表。
- CSV/JSON 导入使用 `pandas.DataFrame.to_sql`，按批次提交。
- `if_exists` 支持 `append`、`replace`、`fail`。
- 表结构反射有缓存；`replace` 后会清理对应缓存。

## 8. 审计

`AuditLogger` 追加 JSONL：

```json
{"timestamp":"2026-01-01T00:00:00+00:00","event":"http_request","method":"GET","path":"/v1/sources","status":200,"duration_ms":3.2,"client":"127.0.0.1"}
```

写操作额外记录 `source`、`table` 和 `affected`，不记录行内容。

## 9. 测试策略

- 配置：环境变量、相对路径、默认数据源、非法字段。
- 数据库：SQLite 内存/文件库，验证 ping、表反射、白名单、只读连接。
- 查询：过滤、排序、分页、列选择、类型转换。
- 写入：批量插入、条件删除、只读拒绝。
- IO：CSV/JSON 导出与导入。
- API：API Key、健康检查、元数据、分页、写入、审计。
- CLI：sources、ping、tables、query、load、init。

## 10. 非目标

- 不内置业务表、机构配置、内部接口地址或凭据。
- 不提供完整的 ETL 调度系统。
- 不替代数据库权限体系；数据库账号本身仍应遵循最小权限原则。
- 不提供任意 SQL 的 HTTP 接口。
