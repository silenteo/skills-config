#!/bin/bash
# AI记忆系统备份脚本
# 每天自动运行，将三套记忆系统 + Skills配置推送到GitHub + 本地备份

LOG="/Users/jinhai/AI-Backup/backup.log"
T9="/Volumes/T9/AI-Backup"
ICLOUD="$HOME/Library/Mobile Documents/com~apple~CloudDocs/AI-Backup"
SKILLS_DIR="$HOME/AI-Backup/skills-config"
mkdir -p ~/AI-Backup $T9 $ICLOUD $SKILLS_DIR

echo "" >> $LOG
echo "=== $(date) ===" >> $LOG

# --- 1. 先生成 Skills 配置备份（内容要先就位）---
echo "生成 Skills 配置..." >> $LOG
rsync -a --delete /Users/jinhai/.openclaw/skills/ "$SKILLS_DIR/openclaw-skills/" >> $LOG 2>&1
rsync -a --delete /Users/jinhai/.workbuddy/skills/ "$SKILLS_DIR/workbuddy-skills/" >> $LOG 2>&1
rsync -a --delete ~/.openclaw/workspace/ "$SKILLS_DIR/openclaw-workspace/" >> $LOG 2>&1
cp ~/AI-Backup/backup.sh "$SKILLS_DIR/" 2>/dev/null
crontab -l > "$SKILLS_DIR/crontab.txt" 2>/dev/null
[ -f ~/.mcp.json ] && cp ~/.mcp.json "$SKILLS_DIR/mcp.json"
echo "Skills配置生成完成" >> $LOG

# --- 2. GitHub 云备份 ---
GITHUB_TOKEN=$(gh auth token 2>/dev/null)
if [ -n "$GITHUB_TOKEN" ]; then
    for repo in alpha xiaoqv xiaoq; do
        echo "备份 $repo (GitHub)..." >> $LOG
        cd "/Users/jinhai/.${repo}/memory" 2>/dev/null || continue
        git add -A 2>/dev/null
        git commit -m "Backup $(date '+%Y-%m-%d %H:%M')" 2>/dev/null
        git push origin main >> $LOG 2>&1
        echo "$repo: $?" >> $LOG
    done
    # Skills 配置 GitHub 备份
    echo "备份 skills-config (GitHub)..." >> $LOG
    mkdir -p ~/AI-Backup/skills-config-git
    cp -r "$SKILLS_DIR/openclaw-skills" ~/AI-Backup/skills-config-git/
    cp -r "$SKILLS_DIR/workbuddy-skills" ~/AI-Backup/skills-config-git/
    cp "$SKILLS_DIR/backup.sh" ~/AI-Backup/skills-config-git/ 2>/dev/null
    cp "$SKILLS_DIR/crontab.txt" ~/AI-Backup/skills-config-git/ 2>/dev/null
    cd ~/AI-Backup/skills-config-git 2>/dev/null && {
        git add -A 2>/dev/null
        git commit -m "Skills backup $(date '+%Y-%m-%d %H:%M')" 2>/dev/null
        git push origin main >> $LOG 2>&1
        echo "skills-config: $?" >> $LOG
    }
else
    echo "GitHub未登录，跳过云备份" >> $LOG
fi

# --- 3. T9 移动硬盘备份 ---
if [ -d "$T9" ]; then
    echo "备份到 T9 移动硬盘..." >> $LOG
    rsync -a --delete --exclude='._*' /Users/jinhai/WorkBuddy/Claw/.workbuddy/memory/ "$T9/alpha/" >> $LOG 2>&1
    rsync -a --delete --exclude='._*' /Users/jinhai/.openclaw/memory/ "$T9/xiaoqv/" >> $LOG 2>&1
    rsync -a --delete --exclude='._*' /Users/jinhai/.qclaw/workspace/memory/ "$T9/xiaoq/" >> $LOG 2>&1
    rsync -a --delete --exclude='._*' "$SKILLS_DIR/" "$T9/skills-config/" >> $LOG 2>&1
    echo "T9备份: OK" >> $LOG
else
    echo "T9未连接，跳过本地备份" >> $LOG
fi

# --- 4. iCloud Drive 备份 ---
if [ -d "$ICLOUD" ]; then
    echo "备份到 iCloud..." >> $LOG
    rsync -a --delete /Users/jinhai/WorkBuddy/Claw/.workbuddy/memory/ "$ICLOUD/alpha/" >> $LOG 2>&1
    rsync -a --delete /Users/jinhai/.openclaw/memory/ "$ICLOUD/xiaoqv/" >> $LOG 2>&1
    rsync -a --delete /Users/jinhai/.qclaw/workspace/memory/ "$ICLOUD/xiaoq/" >> $LOG 2>&1
    rsync -a --delete "$SKILLS_DIR/" "$ICLOUD/skills-config/" >> $LOG 2>&1
    echo "iCloud备份: OK" >> $LOG
else
    echo "iCloud未连接，跳过备份" >> $LOG
fi

echo "备份完成" >> $LOG
