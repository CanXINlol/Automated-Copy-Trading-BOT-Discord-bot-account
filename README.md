# IBKR Copy Trading System

Discord 跟单 → IBKR 自动执行

## 文件结构

```
ibkr-copytrade/
├── src/
│   ├── main.py             # 入口
│   ├── signal_parser.py    # Discord消息解析
│   ├── ibkr_trader.py      # IBKR 下单
│   ├── risk_manager.py     # 风控
│   ├── discord_listener.py # Discord Bot
│   ├── config.py           # 配置加载
│   └── test_parser.py      # 解析器测试
├── config/
│   └── config.yaml         # ← 修改这里
├── logs/
└── requirements.txt
```

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置 Discord Bot

1. 去 https://discord.com/developers/applications 创建 Bot
2. 开启 **Message Content Intent**（Settings → Bot → Privileged Gateway Intents）
3. 把 Bot 邀请进你的 Discord 服务器（需要 `Read Messages` 权限）
4. 右键目标频道 → **复制频道 ID**（需先开启开发者模式：用户设置 → 高级 → 开发者模式）

### 3. 配置 IBKR

打开 **TWS** 或 **IB Gateway**：
- File → Global Configuration → API → Settings
- 勾选 **Enable ActiveX and Socket Clients**
- 勾选 **Allow connections from localhost only**
- Port 确认（Paper: `7497`，Live: `7496`）

### 4. 修改 config.yaml

```yaml
ibkr:
  port: 7497          # paper trading
  account: ""         # 留空自动选

risk:
  allowed_traders:
    - "猫猫王"
    - "18倍佬"
  max_position_pct: 0.35    # 最大跟单仓位 35%
  daily_loss_limit_pct: 0.05 # 日亏损熔断 5%

discord:
  token: "YOUR_BOT_TOKEN"
  channel_ids:
    - 1234567890123456789
```

### 5. 先跑测试

```bash
cd src
python -m pytest test_parser.py -v
```

### 6. 启动

```bash
cd src
python main.py
```

## 信号格式支持

| 关键词 | 动作 | 订单类型 |
|--------|------|----------|
| `买入` / `新增买入` | BUY | 限价单（参考价+滑点） |
| `卖出` / `减仓卖出` | SELL | 限价单 |
| `清仓卖出` | CLOSE | 按实际持仓市价卖出 |
| 成交价为 `无` | 任意 | 市价单 |

## 股数计算逻辑

```
delta_value = 账户净值 × (目标仓位% - 当前仓位%)
股数 = floor(|delta_value| / 参考价)
```

跟的是**仓位比例变动**，不是绝对金额，自动适配你的账户大小。

## 风控说明

| 检查项 | 默认值 | 说明 |
|--------|--------|------|
| 交易员白名单 | 猫猫王、18倍佬 | 不在列表的信号丢弃 |
| 仓位上限 | 35% | 超过则拒单 |
| 日亏损熔断 | 5% | 达到则当天停止 |
| 价格漂移 | 3% | 信号价与实时价偏差过大则拒单 |

## ⚠️ 注意事项

- **先用 Paper Trading 测试至少一周再切实盘**
- IBKR TWS/Gateway 必须保持运行
- Bot Token 不要提交到 Git（加入 .gitignore）
- 跟单有延迟（Discord延迟 + 网络 + 撮合），成交价会偏差
