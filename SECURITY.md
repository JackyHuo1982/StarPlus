# 安全与隐私 · Security

## 私密报告

请通过已有的私密联络方式直接联系仓库所有者。若仓库已启用 GitHub 私密漏洞报告，也可使用其私密报告入口。此仓库不承诺已启用该服务。没有可用私密渠道时，先索取联系途径，普通 Issue、PR、讨论和提交说明中不要提供漏洞细节或示例密钥。

仅提供涉及平台、版本或提交号、非敏感复现步骤、影响、必要的脱敏时间范围。不得发送孩子的姓名、照片、手机号、题图、作答、设备配对码、管理码、完整提示词、实际 API 请求头或原始日志。使用虚构题目重现。

## 评审范围

| 路径或功能 | 需要注意的情况 |
|---|---|
| 学生端、H5、手机配对 | 扫码链接和浏览器凭据仅在受控设备上使用。家庭 LAN 测试不向公网开放 |
| 家长后台、模型调用 | 不复制管理码与供应商密钥。检查导出、截图和监控信息中的题干及请求内容 |
| 数据和恢复 | 禁止将备份解密到仓库中。分别保管源码、[StarPlus-Installer-Data](https://github.com/JackyHuo1982/StarPlus-Installer-Data) 中的加密备份和解密材料 |
| Windows、APK | 家庭版安装程序可携带私人配置。禁止作为演示下载、Release、附件或 CI 产物 |
| 文档和 CI | 不使用正式账号或密钥构建文档。避免公开托管、外部分析、原始测试录屏和可识别设备路径 |

## 发现暴露时

停止继续分发，通知所有者并限制受影响内容访问。由所有者确定需撤销或轮换的凭据、配对和签名，检查已生成的构建物、镜像、日志和历史版本。经授权后再处理历史记录。保留最小必要审计证据。完成复核前暂停发布。

本项目仍在私有准备阶段，没有对外承诺版本支持期限。请以版本记录标注的核对范围为准。

## English

Contact the repository owner through an established private channel or use private vulnerability reporting if available. Ask for a channel before disclosing sensitive details. Provide a sanitized, synthetic reproduction and affected release. Do not post real student data, pairing links, family packages or credentials to issues, CI or pull requests. Stop distribution and notify the owner immediately if sensitive material is exposed.
