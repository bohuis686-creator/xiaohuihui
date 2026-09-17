# Contributing

第一阶段最需要真实故障反馈和能重现误诊的测试。

1. 先搜索已有 Issues，说明系统、版本、现象和预期。
2. 不上传密钥、登录文件、原始日志、完整配置或私人对话。
3. 每个检查规则必须区分“观察到的事实”和“可能原因”。
4. 修改规则时补充最小的模拟案例。网络测试只使用 mock 或回环服务，不依赖真实账户。
5. 运行 `python -m unittest discover -s tests -v`。
6. 在 PR 中说明用户问题、行为变化、验证方法和剩余边界。

不得通过关闭证书校验、自动清空配置或未经用户选择更改网络环境来“修复”问题。

English: small, tested changes welcome. Never submit secrets or raw user logs. Every diagnosis must distinguish evidence from inference. Keep network tests local, and explain what the check cannot establish.
