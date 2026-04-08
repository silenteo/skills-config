---
name: 阿尔法记忆
description: "阿尔法四层记忆系统。模仿 memory-tencentdb 插件设计，提供 L0 原始对话记录、L1 结构化记忆提取、L2 场景块管理、L3 用户画像生成，以及语义 + 关键词混合搜索。触发词：recall、记忆召回、记住这个、从记忆中搜索、memory capture、memory recall、生成画像、场景分析"
---

# 阿尔法记忆系统

四层记忆架构，受 memory-tencentdb 设计启发：

| 层级 | 功能 | 存储位置 |
|------|------|---------|
| L0 | 原始对话记录 | SQLite conversations 表 |
| L1 | LLM 提取的结构化记忆 | SQLite memories 表 + FTS5 |
| L2 | 场景聚合块（LLM 归纳主题） | SQLite scenes 表 |
| L3 | 用户画像（LLM 综合合成） | ~/.alpha-memory/persona.md |

**数据目录**: `~/.alpha-memory/`  
**MCP Server**: `alpha-memory`（stdio 模式）

---

## MCP 工具调用方式

本 Skill 通过 MCP server `alpha-memory` 提供以下 7 个工具：

### 1. memory_capture — 捕获记忆
```json
{
  "session_key": "会话标识",
  "messages": [
    {"role": "user", "content": "..."},
    {"role": "assistant", "content": "..."}
  ]
}
```
L0 原始记录 + L1 LLM 提取，自动去重存储。

### 2. memory_recall — 召回记忆
```json
{
  "query": "搜索词",
  "mode": "hybrid",
  "top_k": 5
}
```
`mode` 可选: `hybrid`(默认)、`keyword`(FTS5+LIKE)、`semantic`(TF-IDF向量)

### 3. memory_process — 触发处理管线
```json
{"level": "full"}
```
`level` 可选: `full`(L2+L3) | `l2`(场景提取) | `l3`(画像生成)

### 4. memory_stats — 查看统计
```json
{}
```

### 5. memory_get_persona — 获取用户画像
```json
{}
```

### 6. memory_search_conversations — 搜索原始对话
```json
{"query": "查询词", "top_k": 5}
```

### 7. memory_configure — 配置 LLM
```json
{
  "api_key": "your-key",
  "model": "gpt-4o-mini",
  "base_url": "https://api.openai.com/v1"
}
```

---

## 常见使用场景

### 当用户说"记住这件事 / 记录下来"
1. 调用 `memory_capture`，session_key 用当前日期
2. messages 包含本轮对话的关键内容

### 当对话开始前 / 用户提到历史背景
1. 调用 `memory_recall`，query 用对话主题关键词
2. 将返回的记忆注入到上下文

### 每次对话结束时（实质性工作完成后）
1. 调用 `memory_capture` 将本次对话捕获
2. 检查是否需要调用 `memory_process` 更新场景和画像

### 当用户问"你还记得我吗 / 我们之前说过什么"
1. 先调用 `memory_recall` 搜索相关记忆
2. 再调用 `memory_search_conversations` 查找原始对话
3. 整合结果后回答

---

## 记忆类型 (memory_type)

| 类型 | 说明 |
|------|------|
| preference | 用户偏好、习惯、风格 |
| fact | 客观事实、项目状态 |
| rule | 规则、约定、流程 |
| project | 项目、任务、进度 |
| context | 当前情境、背景目标 |
| team | 团队成员、角色关系 |
| general | 通用记忆 |

---

## 注意事项

- **LLM 依赖**：`memory_capture` 和 `memory_process` 需要 LLM API（先用 `memory_configure` 配置）
- **离线搜索**：`memory_recall` 在 L1 已有数据时可完全离线（keyword/like模式不需要 LLM）
- **手动触发 L2/L3**：处理管线不自动运行，需主动调用 `memory_process`
- **数据位置**：`~/.alpha-memory/memory.db`（可用 DB Browser 直接查看）
