# 问答引用和商品来源链接

## 中文问答

用户询问发票时，模型处理问句，输出知识条目标识或服务意图。业务后端根据条目标识读取当前知识库里的政策正文、标题、出处和版本，然后在聊天响应的 `sources` 中返回这些元数据。问候、致谢、域外请求或退款状态追问可以没有政策引用。

在公网使用 BGE 对“在哪里申请开票？”提问，实际得到的第一条引用为 `invoice`，出处是“课程演示商店 · 发票申请指南”，版本为 `seed-v1`。网页点击项目会打开站内资料卡。该引用没有外部网址。知识来自[演示政策](../data/faq.seed.json)，服务端组装见 [ChatService](../backend/src/main/java/edu/course/faq/chat/ChatService.java)，展示见 [SourceDialog](../frontend/src/components/knowledge/SourceDialog.vue)。

## 商品

搜索或排序模型从候选商品中返回标识和排名。Java 后端根据标识查商品目录，读取已随目录保存的 `sourceUrl`。只有通过地址检查的数据才随商品一起返回。网页“查看来源链接”使用这个字段。

公网商品 `us:B07QMMJYHC` 的来源链接指向 Amazon ESCI 发布仓库的一次固定提交。这批目录条目使用同一数据版本，所以不同商品可能显示相同的来源地址。商品标识可用于在该版本里定位相应记录。[该版本的 ESCI 数据](https://github.com/amazon-science/esci-data/tree/7916cdf6ab75a462e77f20ab40428a10923998d5)

预处理阶段还会按 ASIN 拼出形如 `https://www.amazon.com/dp/{ASIN}` 的候选详情地址，标记为未核实实时状态。当前商品 API 提供数据出处，网页不把候选地址展示为可以购买或有货的依据。[数据预处理](../data/sources/prepare_esci_products.py) · [商品目录](../backend/src/main/java/edu/course/faq/product/ProductCatalog.java) · [页面来源按钮](../frontend/src/components/products/ProductBrowser.vue)
