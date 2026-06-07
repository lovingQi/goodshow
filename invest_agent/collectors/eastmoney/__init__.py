"""eastmoney 直连采集器（资金面）。

说明：本环境 akshare(requests) 访问 eastmoney 经本地代理会 RemoteDisconnected，
但 httpx 直连 eastmoney 经同一代理稳定可用，故资金面改用 httpx 直连 eastmoney 接口。
"""
