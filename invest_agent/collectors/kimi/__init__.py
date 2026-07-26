"""Kimi Datasource 采集器（会员专业数据库直连）。

通过 Kimi Code OAuth 凭证直连 datasource 工具端点
(`api.kimi.com/coding/v1/tools`)，用 Kimi 会员额度调用
`stock_finance_data` / `tianyancha` 等专业数据源，无需各数据商账号。

分层（镜像 jianwei/ 模式，全部同步 httpx）：
- identity：X-Msh-* 设备身份头
- credential_store：本地凭证读写 + 本机 Kimi Code 凭证导入
- oauth：设备码登录 + token 刷新
- client：datasource 工具调用（get_data_source_desc / call_data_source_tool / 股票行情）
"""
