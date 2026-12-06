# QQ 风格重做记录

用户反馈：上一版“太有 AI 味”，字体、UI 与代码组织未体现成熟项目参考；明确要求参考腾讯 QQ 客户端，使用生图模型制作小 UI。

## 已核查参考

- QQ Windows 官网：<https://im.qq.com/pcqq/index.shtml>。浏览器读取到 9.9.37（2026-11-03）的官方产品页面；公开网页并未提供可直接复用的完整应用源码。
- 腾讯 TUIKit Vue3 官方文档：<https://cloud.tencent.com/document/product/269/123108>。
- 腾讯 TUIKit Vue3 组件与状态目录：<https://github.com/Tencent-RTC/TUIKit_Vue3/blob/main/README.md>。

参考范围是聊天工作区的布局与组件职责：工具栏／会话列表／聊天区；消息列表、输入框、聊天头部、资料栏和状态管理分别实现。没有声称使用 QQ 的内部源码，也没有接入腾讯账号、通讯录或商业 IM SDK。

## 本项目设计决定

- 去掉大型校名横幅、学术宣传标题、常驻资料面板和过多的卡片。
- 使用系统无衬线字体，正文 14px、标题 16px、会话名 14px；浅灰背景、白色接收气泡和蓝色发送气泡。
- 学校信息放在侧栏底部与“关于项目”。主题仍是购物客服，科大身份不压过聊天内容。
- 保留原后端，视觉预览用独立参数明确标识；没有将样例对话记作模型实验。

## 生图素材

用户要求后已调用 image generation 工具生成透明背景原创校园小鸟、书本、包裹与对话气泡插画。文件：`frontend/public/assets/chat-companion.png`。它是本项目原创角色，不是 QQ 企鹅或科大校徽。小图用于聊天空状态与资料栏，未替代可交互的文字和按钮。

关键提示词：transparent UI illustration, original cream-white cloud-shaped bird, pale blue scarf and wings, notebook, tiny parcel, subtle clay material, generous negative space, no text or logos。
