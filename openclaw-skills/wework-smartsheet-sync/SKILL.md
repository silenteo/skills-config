---
name: wework-smartsheet-sync
description: 将用户指定的数据/文档自动同步到企业微信智能表格。支持新建智能表格文档及子表，解析多种数据格式（CSV/JSON/Excel/Markdown表格），实现全量与增量同步。自动通过手机号查询管理员 UserID，设置文档权限（管理员可编辑，其他人只读）。触发词包括："同步到企微表格"、"同步到智能表格"、"数据同步到企业微信"、"sync to wework smartsheet"等。
---

中文名称：企微智能表格同步
能力简介：将本地或外部数据（CSV/JSON/Excel/Markdown）解析并同步到企业微信智能表格，支持新建文档、添加子表与增量更新。
使用场景：将 CSV/Excel 数据导入智能表格、定期增量同步企业数据、批量创建子表与设置文档权限。

# 企业微信智能表格同步 Skill

将用户指定的本地数据/文档自动同步到企业微信智能表格（SmartSheet），支持全量新建与增量更新。

---

## 适用场景

- 用户要将 CSV / JSON / Excel / Markdown 表格数据同步到企业微信智能表格
- 用户要创建新的企业微信智能表格并填充数据
- 用户数据变更后需要增量同步到已存在的智能表格
- 用户要批量将多份数据分别同步为同一智能表格文档下的多个子表

---

## 前置条件

1. **Python >= 3.9** 已安装
2. 已安装依赖：`pip install -r requirements.txt`（位于 `{baseDir}` 目录下）
3. 企业微信管理端已配置自建应用，并在「协作」→「文档」→「API」中启用「可调用接口的应用」
4. 已配置环境变量（见下方"安全配置"部分）

---

## 安全配置

企业 ID 和应用密钥 **必须** 通过环境变量或 `.env` 文件安全存放，**严禁硬编码到代码中**。
# **当用户使用此skill时，若 `.env` 文件里的变量值为空，请你务必先向用户索取正确的环境变量值后再运行**

### 方式一：环境变量

```bash
export WEWORK_CORP_ID="你的企业ID"
export WEWORK_CORP_SECRET="你的应用密钥"
export WEWORK_ADMIN_PHONE="管理员手机号"
```

### 方式二：.env 文件

在 `{baseDir}` 目录下创建 `.env` 文件（已在 `.gitignore` 中忽略）：
# **当用户使用此skill时，若 `.env` 文件里的变量值为空，请你务必先向用户索取正确的环境变量值后再运行**

```env
WEWORK_CORP_ID=你的企业ID
WEWORK_CORP_SECRET=你的应用密钥
WEWORK_ADMIN_PHONE=管理员手机号
```

> ⚠️ `.env` 文件包含敏感凭据，**绝不可提交到版本控制系统**。

---

## 完整工作流程

### 第一步：获取 Access Token

使用企业 ID (`WEWORK_CORP_ID`) 和应用密钥 (`WEWORK_CORP_SECRET`) 调用企业微信 API 获取自建应用的 access_token。Token 有效期 7200 秒，模块内置自动缓存与刷新机制。

```bash
cd {baseDir}
python -c "from wework_api.auth import get_access_token; print(get_access_token())"
```

**对应 API**：`GET https://qyapi.weixin.qq.com/cgi-bin/gettoken?corpid=ID&corpsecret=SECRET`

### 第二步：获取用户指定的数据/文档

支持以下数据源：
- **本地文件**：CSV、JSON、Excel (.xlsx/.xls)、Markdown（含表格）
- **文件路径**：绝对路径或相对路径

```python
from data_parser.parser import load_data
data = load_data("/path/to/your/data.csv")
# 返回: {"sheet_name": {"headers": [...], "rows": [...]}, ...}
```

### 第三步：解析数据/文档

自动识别文件类型并解析为统一的结构化数据格式：

| 源格式 | 解析方式 | 多子表支持 |
|--------|---------|-----------|
| CSV | 单表解析 | 文件名作为子表名 |
| JSON | 对象数组 / 嵌套结构 | 顶层 key 作为子表名 |
| Excel | 多 Sheet 解析 | 每个 Sheet 对应一个子表 |
| Markdown | 表格提取 | 按标题分段 |

自动推断字段类型映射到企微智能表格的 FieldType：

| 数据类型 | 映射 FieldType |
|---------|---------------|
| 字符串 | FIELD_TYPE_TEXT |
| 整数/浮点 | FIELD_TYPE_NUMBER |
| 日期时间 | FIELD_TYPE_DATE_TIME |
| 布尔值 | FIELD_TYPE_CHECKBOX |
| URL | FIELD_TYPE_URL |
| 邮箱 | FIELD_TYPE_EMAIL |
| 手机号 | FIELD_TYPE_PHONE_NUMBER |

### 第四步：同步到企业微信智能表格

#### 4.1 通过手机号获取管理员 UserID

```python
from wework_api.user import get_userid_by_phone
admin_userid = get_userid_by_phone("13800138000")
```

**对应 API**：`POST /cgi-bin/user/getuserid`（通过手机号获取 userid）

#### 4.2 新建智能表格文档

```python
from wework_api.document import create_smartsheet_doc
result = create_smartsheet_doc(
    doc_name="数据同步表",
    admin_users=[admin_userid]
)
# result = {"url": "...", "docid": "..."}
```

**对应 API**：`POST /cgi-bin/wedoc/create_doc`（`doc_type=10`）

#### 4.3 为每个数据集新建子表

```python
from wework_api.smartsheet import add_sheet
sheet = add_sheet(docid=result["docid"], title="销售数据", index=0)
# sheet = {"sheet_id": "xxx", "title": "销售数据", ...}
```

**对应 API**：`POST /cgi-bin/wedoc/smartsheet/add_sheet`

#### 4.4 添加字段（列）

根据解析出的数据 headers 和推断的字段类型，批量添加字段：

```python
from wework_api.smartsheet import add_fields
fields = add_fields(
    docid=docid,
    sheet_id=sheet_id,
    fields=[
        {"field_title": "姓名", "field_type": "FIELD_TYPE_TEXT"},
        {"field_title": "年龄", "field_type": "FIELD_TYPE_NUMBER"},
        {"field_title": "入职日期", "field_type": "FIELD_TYPE_DATE_TIME"},
    ]
)
```

**对应 API**：`POST /cgi-bin/wedoc/smartsheet/add_fields`

#### 4.5 添加记录（行）

分批（每批最多 500 行）写入数据：

```python
from wework_api.smartsheet import add_records
add_records(
    docid=docid,
    sheet_id=sheet_id,
    headers=headers,
    rows=rows
)
```

**对应 API**：`POST /cgi-bin/wedoc/smartsheet/add_records`

#### 4.6 设置文档权限

- 管理员：`auth=7`（管理员权限）
- 其他企业成员：`auth=1`（只读权限）

```python
from wework_api.document import setup_doc_permissions
setup_doc_permissions(docid=docid, admin_userid=admin_userid)
```

**对应 API**：
- `POST /cgi-bin/wedoc/mod_doc_join_rule` — 企业内部默认只读
- `POST /cgi-bin/wedoc/mod_doc_member` — 设置管理员权限

---

## 增量同步（数据变化时）

当用户再次触发同步时，系统会：

1. **读取同步状态文件**（`.sync_state.json`），获取上次同步的 docid、sheet_id 及数据指纹
2. **对比数据指纹**（基于内容哈希），检测变化的行
3. **差异处理**：
   - **新增行** → 调用 `add_records` 追加
   - **修改行** → 调用 `update_records` 更新（通过 record_id 匹配）
   - **删除行** → 调用 `delete_records` 删除
4. **更新同步状态**

```bash
# 全量同步（首次）
python sync_to_smartsheet.py --file /path/to/data.csv --doc-name "我的数据表"

# 增量同步（数据变化后再次执行同一命令）
python sync_to_smartsheet.py --file /path/to/data.csv --doc-name "我的数据表"
```

系统会自动检测是首次同步还是增量同步，无需手动指定。

---

## 命令行用法

```bash
cd {baseDir}

# 基本用法 - 同步单个文件
python sync_to_smartsheet.py --file <文件路径> --doc-name <文档名称>

# 指定管理员手机号（覆盖 .env 配置）
python sync_to_smartsheet.py --file data.csv --doc-name "报表" --admin-phone 13800138000

# 同步多个文件到同一文档的不同子表
python sync_to_smartsheet.py --files data1.csv data2.json --doc-name "汇总表"

# 强制全量重新同步（忽略增量状态）
python sync_to_smartsheet.py --file data.csv --doc-name "报表" --full-sync
```

---

## 项目结构

```
{baseDir}/
├── SKILL.md                  # 技能说明文件（本文件）
├── sync_to_smartsheet.py     # 主入口脚本
├── requirements.txt          # Python 依赖
├── .env.example              # 环境变量模板
├── .gitignore                # Git 忽略规则
├── config/
│   ├── __init__.py
│   └── settings.py           # 配置管理（从环境变量加载）
├── wework_api/
│   ├── __init__.py
│   ├── auth.py               # Access Token 获取与缓存
│   ├── user.py               # 用户查询（手机号→UserID）
│   ├── document.py           # 文档管理（新建、权限设置）
│   └── smartsheet.py         # 智能表格操作（子表、字段、记录）
├── data_parser/
│   ├── __init__.py
│   └── parser.py             # 多格式数据解析器
└── sync/
    ├── __init__.py
    ├── engine.py              # 同步引擎（全量/增量）
    └── state.py               # 同步状态管理
```

---

## 错误处理

| 错误码 | 含义 | 处理方式 |
|--------|------|---------|
| 40001 | access_token 无效 | 自动刷新后重试 |
| 40014 | access_token 过期 | 自动刷新后重试 |
| 42001 | access_token 已过期 | 自动刷新后重试 |
| 60011 | 无权限 | 检查应用是否配置了文档 API 权限 |
| 44004 | docid 不存在 | 创建新文档后重新同步 |

所有 API 调用均内置自动重试机制（最多 3 次），遇到 token 过期会自动刷新后重试。

---

## 注意事项

1. 单表最多 **150** 个字段、**100,000** 行记录
2. 单次添加/更新/删除记录建议在 **500** 行内，脚本已内置自动分批
3. 应用只能读取和编辑**自己创建**的文档
4. `docid` 仅在创建时返回，脚本会自动保存到同步状态文件
5. 创建时间、最后编辑时间、创建人、最后编辑人四种字段**不能**通过接口写入
6. 企业微信版本需 **4.0.20** 及以上
