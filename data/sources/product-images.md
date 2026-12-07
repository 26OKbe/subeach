# 商品配图

购物首页、商品库和详情共用 `frontend/public/assets/product-images.json`，以美国站商品 ASIN 为键。原始展示库的 500 件中有 384 件配到原图。扩充的 150 件均已按相同 ASIN 从 SQID 找到原图，扩容版覆盖 **534/650（82.2%）**。另外 116 件使用界面标明的示意或缺图状态。下表列出扩容后的来源统计。[扩充目录与复现方法](../catalog/expanded-v1/README.md)

| 图片元数据来源 | 本次使用条数 | 匹配方法 |
| --- | ---: | --- |
| SQID | 258 | 使用美国站商品的相同 ASIN 联接固定版本中的两张图片 URL 表。排除了默认视频背景。 |
| J-MADRAL/AmazonESCI | 219 | 通过公开的 ID 与偏移表，只取对应 ASIN 的目录记录。校验返回的字节范围、条目标识及与本地目录完全相同的标题。 |
| Amazon ASIN 图片服务 | 57 | 请求含完整 ASIN 的 Amazon 图片链接，检查返回的实际图像。57 项另经浏览器全部渲染，并按条目标题检查缩略图。 |

SQID 的元数据由 Crossing Minds 发布，数据卡列出 MIT 许可。J-MADRAL/AmazonESCI 的元数据采用 CC BY 4.0。此处从两者选出与展示目录相符的 URL，并记录来源。照片由来源服务器提供，项目分发的是索引。每条记录同时给出原始商品页，方便按 ASIN 追溯。[SQID 固定版本](https://huggingface.co/datasets/crossingminds/shopping-queries-image-dataset/tree/d8b4aa89ea8a4238b4c2fa30d6da1fdde4af82ba) · [J-MADRAL 固定版本](https://huggingface.co/datasets/J-MADRAL/AmazonESCI/tree/b744b3ab0658405819f766c1e0ce053b16e25496) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

在工程根目录加载 `deploy/local-env.ps1`，在数据准备环境安装 `data/sources/requirements.txt` 后，用 `python data/sources/prepare_product_images.py --output work/product-image-audit/pictures-500.json` 重新核查基础库，再运行 `python data/sources/prepare_expanded_catalog.py --base-images work/product-image-audit/pictures-500.json` 扩充。固定元数据按 SHA-256 校验。图片校验包含 HTTPS 来源、响应类型、实际解码、最小尺寸、已知占位图、纯色及跨条目重复内容。基础库审计位于 `work/product-image-audit/matched.json`，150 张新增图片的验收尺寸与内容散列见 `work/product-image-audit/expanded-audit.json`。原站可能更换或撤下图片，再次验证时有效数量可以变化。
