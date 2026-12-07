package edu.course.faq.chat;

import edu.course.faq.product.ProductCatalog.Product;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.regex.Pattern;

/**
 * Answers from the selected catalog row. A missing field never becomes an inferred specification.
 */
final class ProductQuestions {
  private ProductQuestions() {}

  private static final Pattern SERVICE =
      pattern(
          "发票|开票|退款|退[换货单]|退吗|退掉|退回|换货|售后|保修|质保|发货|快递|物流|配送|运费|邮费|包邮|收货|改址|改地址|订单|下单|撤单|取消购买|支付|付款|优惠券|人工客服|转人工");
  private static final Pattern LIVE =
      pattern("价格|价钱|售价|多少钱|多少[元块钱]|什么价|便宜|打折|库存|现货|有货|缺货|补货|还能买|在售|price|stock|available");
  private static final Pattern COLOR = pattern("颜色|什么色|哪种色|配色|红色|黑色|白色|蓝色|color|colour");
  private static final Pattern BRAND = pattern("品牌|牌子|牌的|厂牌|谁生产|厂家|brand|manufacturer");
  private static final Pattern TITLE = pattern("型号|货号|品名|全名|名字|叫什么|model|title");
  private static final Pattern CATALOG_ID =
      pattern("^\\s*(?:us:)?[a-z0-9-]*\\d[a-z0-9-]{2,}\\s*[？?]?\\s*$");
  private static final Pattern COLOR_WORD =
      pattern(
          "\\b(black|brown|white|orange|cream|teal|red|blue|grey|gray|green|gold|yellow|purple|pink|silver|bronze|caramel|beige|clear|navy|maroon|charcoal|tan|ivory|multicolou?r|khaki)\\b");
  private static final Pattern COMPATIBILITY =
      pattern(
          "兼容|适配|适用|能配|能用在|可以用在|能用吗|可以用吗|能连|可以连|能接|支持.*(?:手机|设备|系统|[a-z])|能.*(?:上用|一起用)|compatible|work with|fits? my");
  private static final Pattern DEVICE_MODEL =
      pattern(
          "(?<![a-z0-9-])(?:iphone\\s*\\d+(?:\\s+pro(?:\\s+max)?)?|[a-z]+[-]?\\d+[a-z0-9-]*)(?![a-z0-9-])");
  private static final Pattern FIT_EVIDENCE =
      pattern(
          "compatible|compatibility|designed for|works? with|made for|fits? (?:most|all|some|the|[A-Z0-9])|for (?:sony|iphone|ipad|galaxy|android|windows|macbook|playstation|xbox)");
  private static final Pattern CONNECTION =
      pattern("有线|无线|蓝牙|怎么连|连接方式|连接类型|wired|wireless|bluetooth|connectivity");
  private static final Pattern CONNECTION_EVIDENCE =
      pattern("\\bwired\\b|\\bwireless\\b|bluetooth|connectivity");
  private static final Pattern BOTTLE_QUESTION = pattern("几瓶|多少瓶|每瓶|一瓶|几毫升|多少毫升|液量盎司|多少盎司");
  private static final Pattern BOTTLE_PACK =
      pattern(
          "\\bBottles?\\s*,\\s*(\\d+(?:\\.\\d+)?)\\s*(?:Fl\\.?\\s*Oz\\.?|fluid ounces?)\\s*,\\s*(\\d+)\\s*Count\\b");
  private static final Pattern CONNECTED_TITLE =
      pattern(
          "\\b(wired|wireless)\\s+(?:stereo\\s+|optical\\s+|gaming\\s+|in[- ]ear\\s+|computer\\s+|ergonomic\\s+)*(?:earbuds?|earphones?|headphones?|mouse|mice|keyboards?|headsets?)\\b");
  private static final Pattern CAVEAT =
      pattern(
          "\\b(no|not|non|except|incompatible|only|cannot|without|excludes?|excluding|replacement|converter|adapter)\\b");
  private static final Pattern SOCIAL =
      pattern("^(?:(?:你好|您好|谢谢(?:你|您)?|多谢|辛苦了|再见)[啊呀啦！!。，,？?\\s]*)+$");
  private static final Pattern DESCRIPTION =
      pattern(
          "介绍|特点|功能|描述|参数|规格|尺寸|大小|重量|材质|频响|频率|容量|包装|几瓶|多少瓶|多少毫升|毫安|充电|接口|线长|功率|多长|按键|灵敏度|dpi|用途|有什么|是什么|做什么|有啥|怎么用|详情|识别|编号|商品信息|这款|这件|specs?|features?|details?|describe");
  private static final List<Pattern> PRODUCT_TOPICS =
      List.of(
          BRAND,
          COLOR,
          TITLE,
          LIVE,
          COMPATIBILITY,
          CONNECTION,
          BOTTLE_QUESTION,
          DESCRIPTION,
          CATALOG_ID);

  private static Pattern pattern(String regex) {
    return Pattern.compile(regex, Pattern.CASE_INSENSITIVE | Pattern.UNICODE_CASE);
  }

  static boolean isStoreQuestion(String message) {
    return SERVICE.matcher(message).find() || SOCIAL.matcher(message).matches();
  }

  static boolean isProductQuestion(String message) {
    return PRODUCT_TOPICS.stream().anyMatch(topic -> topic.matcher(message).find());
  }

  private static String excerpt(String value) {
    var text = value.strip();
    return text.codePointCount(0, text.length()) <= 340
        ? text
        : text.substring(0, text.offsetByCodePoints(0, 330)).stripTrailing() + "…";
  }

  private static String evidence(Product p, Pattern pattern, Pattern requiredContext) {
    for (var field :
        List.of(p.attributes().getOrDefault("bulletPoints", ""), p.title(), p.description())) {
      if (requiredContext != null && !requiredContext.matcher(field).find()) continue;
      var match = pattern.matcher(field);
      if (match.find()) {
        int from = Math.max(0, match.start() - 85);
        int to = Math.min(field.length(), match.end() + 150);
        return (from == 0 ? "" : "…")
            + field.substring(from, to).strip()
            + (to == field.length() ? "" : "…");
      }
    }
    return "";
  }

  private static String compatibility(Product p, String message) {
    String original = evidence(p, FIT_EVIDENCE, null);
    if (original.isEmpty()) return "这条资料没有注明适配设备，无法确认您所问的兼容性。";
    var requested = DEVICE_MODEL.matcher(message);
    var notes = new ArrayList<String>();
    boolean quoted = false;
    while (requested.find()) {
      var device = requested.group();
      var exact = pattern("(?<![a-z0-9-])" + Pattern.quote(device) + "(?![a-z0-9-])");
      String specific = evidence(p, exact, FIT_EVIDENCE);
      if (specific.isEmpty()) notes.add("在适配说明中无法确认 " + device + "。");
      else {
        notes.add("资料中涉及 " + device + " 的原文为「" + specific + "」。");
        quoted = true;
      }
    }
    if (notes.isEmpty()) return "适配说明原文为「" + original + "」。仅能核对原文明确列出的设备。";
    if (!quoted) notes.add("已列出的适配说明为「" + original + "」。");
    return String.join("\n", notes);
  }

  private static String connection(Product product, String message) {
    var title = product.title();
    var explicit = CONNECTED_TITLE.matcher(title);
    if (explicit.find() && !CAVEAT.matcher(title).find()) {
      String kind = explicit.group(1).equalsIgnoreCase("wired") ? "有线" : "无线";
      String note =
          message.contains("蓝牙") && !title.toLowerCase(Locale.ROOT).contains("bluetooth")
              ? "仅凭这一描述无法确认蓝牙支持。"
              : "";
      return "商品标题注明" + kind + "连接（" + explicit.group() + "）。" + note;
    }
    String original = evidence(product, CONNECTION_EVIDENCE, null);
    return original.isEmpty() ? "资料未说明连接方式。" : "有关连接方式的原文为「" + original + "」。";
  }

  static String answer(Product product, String message) {
    var parts = new ArrayList<String>();
    if (BRAND.matcher(message).find()) {
      parts.add(product.brand().isBlank() ? "这条资料没有填写品牌。" : "资料中的品牌是 " + product.brand() + "。");
    }
    if (COLOR.matcher(message).find()) {
      String color = product.attributes().getOrDefault("color", "");
      String translated =
          switch (color.toLowerCase(Locale.ROOT)) {
            case "red" -> "红色";
            case "black" -> "黑色";
            case "white" -> "白色";
            case "gray", "grey" -> "灰色";
            case "blue" -> "蓝色";
            case "green" -> "绿色";
            case "brown" -> "棕色";
            case "caramel" -> "焦糖色";
            case "silver" -> "银色";
            case "gold" -> "金色";
            case "pink" -> "粉色";
            case "yellow" -> "黄色";
            default -> "";
          };
      if (!translated.isEmpty()) parts.add("这件商品的颜色是" + translated + "（" + color + "）。");
      else if (COLOR_WORD.matcher(color).find()) parts.add("颜色栏的原文是「" + color + "」。");
      else parts.add("颜色栏没有给出可辨认的色名。商品原名为「" + product.title() + "」。");
    }
    if (TITLE.matcher(message).find()) {
      parts.add("商品原名为「" + product.title() + "」。");
    }
    if (COMPATIBILITY.matcher(message).find()) {
      parts.add(compatibility(product, message));
    }
    if (CONNECTION.matcher(message).find()) {
      parts.add(connection(product, message));
    }
    if (BOTTLE_QUESTION.matcher(message).find()) {
      var bottles = BOTTLE_PACK.matcher(product.title());
      if (bottles.find())
        parts.add("每组 " + bottles.group(2) + " 瓶，每瓶 " + bottles.group(1) + " 液量盎司（fl oz）。");
      else parts.add("这条资料没有可确认的瓶装数量和单瓶容量。商品原名为「" + product.title() + "」。");
    }
    if (LIVE.matcher(message).find()) {
      parts.add("这条历史资料不含实时价格或库存，请以商家的在售页面为准。");
    }
    if (parts.isEmpty()
        && (DESCRIPTION.matcher(message).find() || CATALOG_ID.matcher(message).matches())) {
      String details = product.attributes().getOrDefault("bulletPoints", "");
      if (details.isBlank()) details = product.description();
      parts.add(
          "商品原名为「"
              + product.title()
              + "」。"
              + (details.isBlank() ? "资料没有补充说明。" : "资料摘录：「" + excerpt(details) + "」。"));
    }
    if (parts.isEmpty()) {
      parts.add("针对当前商品，您可以问品牌、颜色、型号或资料里列出的规格。其他信息需要更多依据。");
    }
    return String.join("\n", parts);
  }
}
