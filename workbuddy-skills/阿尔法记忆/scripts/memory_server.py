#!/usr/bin/env python3
"""
阿尔法记忆 MCP Server — 四层记忆系统
L0: 原始对话记录 | L1: 结构化记忆提取 | L2: 场景块管理 | L3: 用户画像

数据目录: ~/.alpha-memory/
"""

import json
import sqlite3
import uuid
import math
import re
import os
import sys
import datetime
import subprocess
from pathlib import Path
from typing import Optional

DATA_DIR = Path.home() / ".alpha-memory"
DATA_DIR.mkdir(exist_ok=True)

DB_PATH = DATA_DIR / "memory.db"
PERSONA_PATH = DATA_DIR / "persona.md"
SCENE_INDEX_PATH = DATA_DIR / "scene_index.json"
COUNTER_FILE = DATA_DIR / "counter.json"
CONFIG_FILE = DATA_DIR / "config.json"

# ============================
# 数据库初始化
# ============================

def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    # 启用 WAL 模式，提升并发读写性能
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn

def init_db():
    db = get_db()
    # L1 结构化记忆
    db.execute("""
        CREATE TABLE IF NOT EXISTS memories (
            id TEXT PRIMARY KEY,
            content TEXT NOT NULL,
            memory_type TEXT NOT NULL DEFAULT 'general',
            priority INTEGER NOT NULL DEFAULT 1,
            scene_name TEXT,
            tags TEXT,
            session_key TEXT,
            session_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            vector TEXT
        )
    """)
    # L0 原始对话
    db.execute("""
        CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY,
            session_key TEXT NOT NULL,
            session_id TEXT,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            timestamp_ms INTEGER,
            vector TEXT
        )
    """)
    # 场景块
    db.execute("""
        CREATE TABLE IF NOT EXISTS scenes (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT,
            summary TEXT,
            memory_ids TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            metadata TEXT
        )
    """)
    # 全文搜索 FTS5（独立表，手动同步）
    db.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
            content, memory_type, scene_name, tags, tokenize='unicode61'
        )
    """)
    db.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS conversations_fts USING fts5(
            content, session_key, tokenize='unicode61'
        )
    """)
    # 计数器
    db.execute("""
        CREATE TABLE IF NOT EXISTS counters (
            key TEXT PRIMARY KEY,
            value INTEGER NOT NULL DEFAULT 0
        )
    """)
    db.commit()
    db.close()

# ============================
# 向量工具（TF-IDF + 余弦相似度）
# ============================

class VectorStore:
    def __init__(self):
        self.vocab: dict[str, int] = {}
        self.idf: dict[str, float] = {}
        self.doc_norms: dict[str, float] = {}

    def _tokenize(self, text: str) -> list[str]:
        text = text.lower()
        tokens = re.findall(r'[\w\u4e00-\u9fff]{2,}', text)
        return tokens

    def _compute_idf(self, texts: list[str]):
        N = len(texts)
        df: dict[str, int] = {}
        for text in texts:
            seen = set(self._tokenize(text))
            for token in seen:
                df[token] = df.get(token, 0) + 1
        for token, df_val in df.items():
            self.idf[token] = math.log((N + 1) / (df_val + 1)) + 1

    def build_index(self, texts: list[str]):
        """从文本列表构建 TF-IDF 索引"""
        all_tokens: set[str] = set()
        for text in texts:
            all_tokens.update(self._tokenize(text))
        self.vocab = {t: i for i, t in enumerate(sorted(all_tokens))}
        self._compute_idf(texts)
        self.doc_norms = {}
        for text in texts:
            vec = self._tfidf_vector(text)
            norm = math.sqrt(sum(v * v for v in vec.values()))
            self.doc_norms[text] = norm if norm > 0 else 1.0

    def _tfidf_vector(self, text: str) -> dict[str, float]:
        tokens = self._tokenize(text)
        tf: dict[str, float] = {}
        for t in tokens:
            tf[t] = tf.get(t, 0) + 1
        max_tf = max(tf.values()) if tf else 1
        vec = {}
        for token, count in tf.items():
            if token in self.vocab and token in self.idf:
                tf_norm = count / max_tf
                vec[token] = tf_norm * self.idf[token]
        return vec

    def vectorize(self, text: str) -> dict[str, float]:
        return self._tfidf_vector(text)

    def cosine_similarity(self, vec1: dict[str, float], vec2: dict[str, float]) -> float:
        dot = sum(vec1.get(k, 0) * vec2.get(k, 0) for k in vec1)
        norm1 = math.sqrt(sum(v * v for v in vec1.values()))
        norm2 = math.sqrt(sum(v * v for v in vec2.values()))
        if norm1 == 0 or norm2 == 0:
            return 0.0
        return dot / (norm1 * norm2)

    def search(self, query: str, texts: list[str], top_k: int = 5) -> list[tuple[int, float]]:
        """返回 (index, score) 列表，按相似度降序"""
        q_vec = self.vectorize(query)
        if not q_vec:
            return []
        scores = []
        for i, text in enumerate(texts):
            t_vec = self.vectorize(text)
            score = self.cosine_similarity(q_vec, t_vec)
            scores.append((i, score))
        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]

# 全局向量索引
global_vs: Optional[VectorStore] = None

def rebuild_vector_index():
    """重建全局向量索引"""
    global global_vs
    db = get_db()
    rows = db.execute("SELECT content FROM memories WHERE vector IS NOT NULL").fetchall()
    texts = [r["content"] for r in rows]
    if texts:
        global_vs = VectorStore()
        global_vs.build_index(texts)
    db.close()

# ============================
# LLM 调用（通过 HTTP API）
# ============================

def get_llm_config() -> dict:
    """获取 LLM 配置"""
    default_cfg = {
        "provider": "openai",
        "model": "gpt-4o-mini",
        "api_key": os.environ.get("OPENAI_API_KEY", ""),
        "base_url": "https://api.openai.com/v1",
    }
    if CONFIG_FILE.exists():
        try:
            cfg = json.loads(CONFIG_FILE.read_text())
            default_cfg.update(cfg)
        except Exception:
            pass
    return default_cfg

def call_llm(system: str, user: str, json_mode: bool = False) -> str:
    """调用 LLM API"""
    cfg = get_llm_config()
    api_key = cfg.get("api_key", "")
    base_url = cfg.get("base_url", "https://api.openai.com/v1")
    model = cfg.get("model", "gpt-4o-mini")

    if not api_key:
        return json.dumps({"error": "No API key configured. Set OPENAI_API_KEY or configure in config.json"})

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    payload: dict = {
        "model": model,
        "messages": messages,
        "temperature": 0.3,
        "max_tokens": 2048,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    try:
        import urllib.request
        import urllib.error
        data = json.dumps(payload).encode()
        req = urllib.request.Request(
            f"{base_url}/chat/completions",
            data=data,
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            result = json.loads(resp.read())
            return result["choices"][0]["message"]["content"]
    except Exception as e:
        return json.dumps({"error": str(e)})

# ============================
# L1: 记忆提取
# ============================

L1_SYSTEM = """你是一个记忆提取专家。从对话中提取结构化记忆条目。

每条记忆包含：
- content: 核心内容（50-200字，描述性语言）
- type: 类型（preference|fact|rule|preference|team|project|context|general）
- priority: 优先级（1-3，3最高）
- tags: 标签数组（3-8个中英文标签）

输出格式为JSON数组，每条记忆为一个对象。
- preference: 用户偏好、习惯、风格偏好
- fact: 客观事实、项目状态、事件
- rule: 规则、约定、流程
- team: 团队成员、角色、关系
- project: 项目、任务、进度
- context: 当前情境、背景、目标"""

def extract_l1_memories(session_key: str, messages: list[dict]) -> list[dict]:
    """从对话消息中提取 L1 记忆"""
    # 构建对话文本
    conv_text = "\n".join([
        f"[{m.get('role','unknown')}]: {m.get('content','')}"
        for m in messages
        if m.get('content')
    ])
    if not conv_text.strip():
        return []

    user_prompt = f"""从以下对话中提取所有值得记忆的信息：

{conv_text[:8000]}

请以JSON数组格式输出，每条记忆包含：content(描述性语言，50-200字), type(preference|fact|rule|project|context|team|general), priority(1-3), tags(3-8个标签数组)。只输出JSON，不要其他文字。"""

    result = call_llm(L1_SYSTEM, user_prompt, json_mode=True)
    try:
        data = json.loads(result)
        if isinstance(data, dict) and "memories" in data:
            memories = data["memories"]
        elif isinstance(data, list):
            memories = data
        elif isinstance(data, dict) and "items" in data:
            memories = data["items"]
        else:
            memories = []
    except Exception:
        # 尝试从文本中提取JSON
        match = re.search(r'\[[\s\S]*\]', result)
        if match:
            try:
                memories = json.loads(match.group())
            except Exception:
                memories = []
        else:
            memories = []

    # 存储到数据库
    db = get_db()
    stored = []
    now = datetime.datetime.now().isoformat()
    for m in memories:
        mid = f"mem_{uuid.uuid4().hex[:12]}"
        content = m.get("content", "")
        mem_type = m.get("type", "general")
        priority = int(m.get("priority", 1))
        tags = ",".join(m.get("tags", []))
        scene = m.get("scene", "")
        vector = ""  # 向量暂存为空，rebuild时填充

        db.execute("""
            INSERT INTO memories (id, content, memory_type, priority, scene_name, tags, session_key, created_at, updated_at, vector)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [mid, content, mem_type, priority, scene, tags, session_key, now, now, vector])
        # 同步到 FTS 表
        db.execute("""
            INSERT INTO memories_fts (content, memory_type, scene_name, tags)
            VALUES (?, ?, ?, ?)
        """, [content, mem_type, scene, tags])
        stored.append({
            "id": mid,
            "content": content,
            "type": mem_type,
            "priority": priority,
            "tags": tags,
        })

    db.commit()
    db.close()

    # 重建向量索引
    rebuild_vector_index()
    return stored

# ============================
# L2: 场景提取
# ============================

def extract_l2_scenes() -> dict:
    """将 L1 记忆按主题聚合成场景块"""
    db = get_db()
    rows = db.execute("""
        SELECT id, content, memory_type, priority, tags
        FROM memories
        ORDER BY priority DESC, created_at DESC
        LIMIT 100
    """).fetchall()
    db.close()

    if not rows:
        return {"scenes": [], "message": "No memories to cluster"}

    memories_text = "\n".join([
        f"[{r['memory_type']}][P{r['priority']}] {r['content']}"
        for r in rows
    ])

    system = """你是一个场景归纳专家。将记忆按主题聚合成场景块。

每个场景包含：
- name: 场景名称（简洁，2-6字中文）
- description: 场景描述（1-2句话）
- summary: 场景总结（3-5句话，总结该场景的核心要点和历史脉络）
- memory_ids: 对应记忆ID列表
- priority: 场景优先级（1-3）

请将相似的记忆归入同一场景。输出JSON对象，包含scenes数组。"""

    user = f"""以下是目前积累的记忆，请按主题分组为场景：

{memories_text}

输出格式：
{{"scenes": [{{"name": "场景名", "description": "描述", "summary": "总结", "priority": 1}}]}}
只输出JSON。"""

    result = call_llm(system, user, json_mode=True)
    try:
        data = json.loads(result)
        scenes = data.get("scenes", [])
    except Exception:
        return {"scenes": [], "error": "Failed to parse scenes"}

    # 写入场景
    db = get_db()
    scene_entries = []
    for scene in scenes:
        sid = f"scene_{uuid.uuid4().hex[:8]}"
        now = datetime.datetime.now().isoformat()
        db.execute("""
            INSERT OR REPLACE INTO scenes (id, name, description, summary, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, [sid, scene["name"], scene.get("description", ""), scene.get("summary", ""), now, now])
        scene_entries.append({"id": sid, "name": scene["name"]})

    db.commit()
    db.close()

    # 更新场景索引
    SCENE_INDEX_PATH.write_text(json.dumps(scene_entries, ensure_ascii=False, indent=2))

    return {"scenes": scene_entries}

# ============================
# L3: 用户画像
# ============================

def generate_l3_persona() -> str:
    """从所有记忆合成用户画像"""
    db = get_db()
    rows = db.execute("""
        SELECT content, memory_type, priority, tags
        FROM memories
        ORDER BY priority DESC, created_at DESC
        LIMIT 200
    """).fetchall()
    db.close()

    if not rows:
        return "# 用户画像\n\n（暂无足够记忆生成画像）"

    memories_text = "\n".join([
        f"[{r['memory_type']}][P{r['priority']}] {r['content']}"
        for r in rows
    ])

    system = """你是一个用户画像专家。根据用户的记忆记录，撰写一份全面的用户画像。

画像应包含：
1. 基本特征：工作风格、沟通偏好、技术背景
2. 核心需求：当前最关注的事、项目、目标
3. 工作习惯：常用的工作方式、工具偏好
4. 团队情况：团队成员、协作风格
5. 重要偏好：已知的明确偏好和习惯
6. 当前状态：正在进行的项目或任务

使用中文撰写，语言自然流畅，不使用列表，而是连贯的段落描述。
在最后标注"（画像生成时间: YYYY-MM-DD）"。"""

    user = f"""根据以下记忆记录，撰写用户画像：

{memories_text[:10000]}"""

    result = call_llm(system, user)
    # 清理 LLM 可能添加的 markdown 格式
    if not result.strip().startswith("#"):
        result = f"# 用户画像\n\n{result}"

    if "（画像生成时间:" not in result:
        result = result.rstrip() + f"\n\n（画像生成时间: {datetime.date.today().isoformat()}）"

    PERSONA_PATH.write_text(result, encoding="utf-8")
    return result

# ============================
# 搜索
# ============================

def search_memories(query: str, mode: str = "hybrid", top_k: int = 10) -> list[dict]:
    """
    搜索记忆
    mode: keyword(BM25/FTS5) | semantic(TF-IDF) | hybrid(两者结合)
    """
    db = get_db()
    results = []

    if mode in ("keyword", "hybrid"):
        # FTS5 全文搜索（独立 fts 表）
        fts_ok = False
        try:
            fts_rows = db.execute(
                "SELECT rowid, bm25(memories_fts) as rank FROM memories_fts WHERE memories_fts MATCH ? ORDER BY rank LIMIT ?",
                [query, top_k * 2]
            ).fetchall()
            for fr in fts_rows:
                mr = db.execute("SELECT * FROM memories WHERE rowid=?", [fr["rowid"]]).fetchone()
                if mr:
                    fts_ok = True
                    results.append({
                        "id": mr["id"],
                        "content": mr["content"],
                        "type": mr["memory_type"],
                        "priority": mr["priority"],
                        "scene": mr["scene_name"] or "",
                        "tags": mr["tags"] or "",
                        "score": min(1.0, abs(fr["rank"]) * 0.1 + 0.3),
                        "mode": "keyword",
                    })
        except Exception:
            pass
        if not fts_ok:
            # Fallback: LIKE 搜索（中文 FTS5 分词不稳定时使用）
            like_rows = db.execute("""
                SELECT * FROM memories WHERE content LIKE ? OR tags LIKE ?
                ORDER BY priority DESC LIMIT ?
            """, [f"%{query}%", f"%{query}%", top_k * 2]).fetchall()
            for r in like_rows:
                results.append({
                    "id": r["id"],
                    "content": r["content"],
                    "type": r["memory_type"],
                    "priority": r["priority"],
                    "scene": r["scene_name"] or "",
                    "tags": r["tags"] or "",
                    "score": 0.4 + r["priority"] * 0.1,
                    "mode": "like",
                })

    if mode in ("semantic", "hybrid"):
        # TF-IDF 向量搜索
        if global_vs is None:
            rebuild_vector_index()
        if global_vs:
            rows = db.execute("SELECT id, content FROM memories").fetchall()
            texts = [r["content"] for r in rows]
            if texts:
                scores = global_vs.search(query, texts, top_k=top_k * 2)
                for idx, score in scores:
                    r = rows[idx]
                    results.append({
                        "id": r["id"],
                        "content": r["content"],
                        "type": "",
                        "priority": 0,
                        "scene": "",
                        "tags": "",
                        "score": score,
                        "mode": "semantic",
                    })

    # 去重并排序
    seen = {}
    for r in results:
        if r["id"] not in seen:
            seen[r["id"]] = r
        else:
            seen[r["id"]]["score"] = max(seen[r["id"]]["score"], r["score"])

    final = sorted(seen.values(), key=lambda x: x["score"], reverse=True)[:top_k]
    db.close()
    return final

def search_conversations(query: str, top_k: int = 5) -> list[dict]:
    """搜索原始对话"""
    db = get_db()
    try:
        rows = db.execute("""
            SELECT c.id, c.session_key, c.role, c.content, c.recorded_at,
                   bm25(conversations_fts) as rank
            FROM conversations_fts f
            JOIN conversations c ON c.rowid = f.rowid
            WHERE conversations_fts MATCH ?
            ORDER BY rank LIMIT ?
        """, [query, top_k]).fetchall()
        results = [dict(r) for r in rows]
    except Exception:
        # Fallback LIKE
        rows = db.execute("""
            SELECT id, session_key, role, content, recorded_at
            FROM conversations WHERE content LIKE ? LIMIT ?
        """, [f"%{query}%", top_k]).fetchall()
        results = [dict(r) for r in rows]
    db.close()
    return results

# ============================
# L0: 对话记录
# ============================

def record_conversation(session_key: str, messages: list[dict]) -> int:
    """记录原始对话到 L0"""
    db = get_db()
    now = datetime.datetime.now().isoformat()
    count = 0
    for m in messages:
        mid = f"conv_{uuid.uuid4().hex[:12]}"
        role = m.get("role", "unknown")
        content = m.get("content", "")
        ts = m.get("timestamp", 0)
        db.execute("""
            INSERT INTO conversations (id, session_key, role, content, recorded_at, timestamp_ms)
            VALUES (?, ?, ?, ?, ?, ?)
        """, [mid, session_key, role, content, now, ts])
        # 同步到 FTS
        db.execute(
            "INSERT INTO conversations_fts (content, session_key) VALUES (?, ?)",
            [content, session_key]
        )
        count += 1
    db.commit()
    db.close()
    return count

# ============================
# MCP Server 实现
# ============================

try:
    from mcp.server import Server
    from mcp.server.stdio import stdio_server
    from mcp.types import Tool, TextContent
    from mcp.server import InitializationOptions
    HAS_MCP = True
except ImportError:
    HAS_MCP = False
    print("ERROR: mcp package not installed. Run: pip install mcp", file=sys.stderr)
    sys.exit(1)

# 初始化数据库
init_db()

server = Server("alpha-memory")

@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="memory_capture",
            description="捕获对话内容并提取结构化记忆（L1）。输入对话消息列表，提取记忆并存储。",
            inputSchema={
                "type": "object",
                "properties": {
                    "session_key": {"type": "string", "description": "会话标识"},
                    "messages": {
                        "type": "array",
                        "description": "对话消息列表，每条包含 role 和 content",
                        "items": {
                            "type": "object",
                            "properties": {
                                "role": {"type": "string"},
                                "content": {"type": "string"}
                            }
                        }
                    }
                },
                "required": ["session_key", "messages"]
            }
        ),
        Tool(
            name="memory_recall",
            description="召回相关记忆。根据查询字符串搜索 L1 记忆，支持 keyword/semantic/hybrid 模式。",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "搜索查询"},
                    "mode": {
                        "type": "string",
                        "description": "搜索模式：keyword(BFTS5) | semantic(TF-IDF) | hybrid(混合)",
                        "default": "hybrid"
                    },
                    "top_k": {"type": "integer", "description": "返回数量", "default": 5}
                },
                "required": ["query"]
            }
        ),
        Tool(
            name="memory_process",
            description="触发 L1→L2→L3 处理管线。从最近记忆生成场景块（L2）和用户画像（L3）。",
            inputSchema={
                "type": "object",
                "properties": {
                    "level": {
                        "type": "string",
                        "description": "处理层级：l1(仅记忆提取) | l2(场景提取) | l3(画像生成) | full(全部)",
                        "default": "full"
                    },
                    "session_key": {"type": "string", "description": "可选：指定会话的会话键"}
                }
            }
        ),
        Tool(
            name="memory_stats",
            description="查看记忆系统统计信息：记忆条数、场景数、最后处理时间等。",
            inputSchema={"type": "object", "properties": {}}
        ),
        Tool(
            name="memory_get_persona",
            description="获取当前用户画像（L3）。",
            inputSchema={"type": "object", "properties": {}}
        ),
        Tool(
            name="memory_search_conversations",
            description="搜索原始对话记录（L0）。",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "top_k": {"type": "integer", "default": 5}
                },
                "required": ["query"]
            }
        ),
        Tool(
            name="memory_configure",
            description="配置 LLM API（API Key、模型、Base URL）。",
            inputSchema={
                "type": "object",
                "properties": {
                    "api_key": {"type": "string"},
                    "model": {"type": "string"},
                    "base_url": {"type": "string"}
                }
            }
        ),
    ]

@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    result: str

    if name == "memory_capture":
        session_key = arguments.get("session_key", "default")
        messages = arguments.get("messages", [])
        count = record_conversation(session_key, messages)
        stored = extract_l1_memories(session_key, messages)
        result = json.dumps({
            "l0_recorded": count,
            "l1_extracted": len(stored),
            "memories": stored[:10]
        }, ensure_ascii=False, indent=2)

    elif name == "memory_recall":
        query = arguments.get("query", "")
        mode = arguments.get("mode", "hybrid")
        top_k = arguments.get("top_k", 5)
        results = search_memories(query, mode, top_k)
        result = json.dumps(results, ensure_ascii=False, indent=2)

    elif name == "memory_process":
        level = arguments.get("level", "full")
        output = {}
        if level in ("l2", "full"):
            scenes = extract_l2_scenes()
            output["l2_scenes"] = scenes
        if level in ("l3", "full"):
            persona = generate_l3_persona()
            output["l3_persona"] = persona[:200] + "..." if len(persona) > 200 else persona
        result = json.dumps(output, ensure_ascii=False, indent=2)

    elif name == "memory_stats":
        db = get_db()
        mem_count = db.execute("SELECT COUNT(*) as c FROM memories").fetchone()["c"]
        conv_count = db.execute("SELECT COUNT(*) as c FROM conversations").fetchone()["c"]
        scene_count = db.execute("SELECT COUNT(*) as c FROM scenes").fetchone()["c"]
        last_mem = db.execute("SELECT created_at FROM memories ORDER BY created_at DESC LIMIT 1").fetchone()
        last_persona = PERSONA_PATH.read_text()[:100] if PERSONA_PATH.exists() else ""
        db.close()
        result = json.dumps({
            "memories": mem_count,
            "conversations": conv_count,
            "scenes": scene_count,
            "data_dir": str(DATA_DIR),
            "db_path": str(DB_PATH),
            "last_memory_time": last_mem["created_at"] if last_mem else None,
            "persona_exists": PERSONA_PATH.exists(),
            "persona_preview": last_persona[:100] if last_persona else None,
        }, ensure_ascii=False, indent=2)

    elif name == "memory_get_persona":
        if PERSONA_PATH.exists():
            result = PERSONA_PATH.read_text(encoding="utf-8")
        else:
            result = "# 用户画像\n\n（暂无画像，请先运行 memory_process 触发 L3 生成）"

    elif name == "memory_search_conversations":
        query = arguments.get("query", "")
        top_k = arguments.get("top_k", 5)
        results = search_conversations(query, top_k)
        result = json.dumps(results, ensure_ascii=False, indent=2)

    elif name == "memory_configure":
        cfg = arguments
        CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2))
        result = json.dumps({"status": "ok", "config": cfg})

    else:
        result = json.dumps({"error": f"Unknown tool: {name}"})

    return [TextContent(type="text", text=result)]

# 启动 stdio server
async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name="alpha-memory",
                server_version="0.1.0",
                capabilities={},
            ),
        )

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
