package com.qadiamond.backend.connector;

import com.qadiamond.backend.core.Problem;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.core.JacksonException;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.function.Consumer;
import com.qadiamond.backend.cloud.CloudClient;

@Component
class FeishuClient {
    private final HttpClient http = HttpClient.newBuilder()
        .connectTimeout(Duration.ofSeconds(8)).followRedirects(HttpClient.Redirect.NEVER).build();
    private final ObjectMapper json;
    private final URI authEndpoint;
    private final URI apiEndpoint;

    FeishuClient(ObjectMapper json,
                 @Value("${qa.feishu.auth-endpoint:https://accounts.feishu.cn/oauth/v3/token}") URI authEndpoint,
                 @Value("${qa.feishu.api-endpoint:https://open.feishu.cn}") URI apiEndpoint) {
        this.json = json;
        this.authEndpoint = authEndpoint;
        this.apiEndpoint = apiEndpoint;
    }

    void verify(String appId, String secret, String type, String documentToken, String tableId) {
        String accessToken = accessToken(appId, secret);
        String path = type.equals("SHEET")
            ? "/open-apis/sheets/v3/spreadsheets/" + documentToken + "/sheets/" + tableId
            : tablePath(documentToken, tableId) + "/fields?page_size=1";
        var data = tableRequest(accessToken, path, null).path("data");
        boolean matches = type.equals("SHEET")
            ? tableId.equals(data.path("sheet").path("sheet_id").asString(""))
            : data.path("items").isArray();
        if (!matches) throw new Problem(502, "飞书返回的表格信息不符合预期");
    }

    String accessToken(String appId, String secret) {
        var credentials = Map.of("grant_type", "client_credentials", "client_id", appId, "client_secret", secret);
        var authRequest = request(authEndpoint).header("Content-Type", "application/json")
            .POST(HttpRequest.BodyPublishers.ofString(json.writeValueAsString(credentials))).build();
        var auth = send(authRequest, "应用认证失败，请检查应用标识、密钥及发布状态");
        String accessToken = auth.path("access_token").asString("");
        if (!accessToken.matches("[A-Za-z0-9._~+/=-]+")) throw new Problem(502, "飞书未返回有效的应用访问令牌");

        return accessToken;
    }

    List<JsonNode> fields(String token, String documentToken, String tableId, Runnable heartbeat) {
        var fields = new ArrayList<JsonNode>();
        pages(token, tablePath(documentToken, tableId) + "/fields?page_size=100", null, "field_id", batch -> {
            heartbeat.run();
            for (var field : batch) {
                if (field.path("field_name").asString("").isBlank()) throw new Problem(502, "飞书字段名称为空");
            }
            fields.addAll(batch);
        });
        return fields;
    }

    private String tablePath(String documentToken, String tableId) {
        return "/open-apis/bitable/v1/apps/" + documentToken + "/tables/" + tableId;
    }

    private JsonNode tableRequest(String token, String path, Object body) {
        var builder = request(apiEndpoint.resolve(path)).header("Authorization", "Bearer " + token);
        if (body == null) builder.GET();
        else builder.header("Content-Type", "application/json").POST(HttpRequest.BodyPublishers.ofString(json.writeValueAsString(body)));
        return send(builder.build(), "无法读取指定表格，请检查表格标识、应用读取权限及文档授权");
    }

    private void pages(String token, String path, Object body, String idField, Consumer<List<JsonNode>> consumer) {
        var cursors = new HashSet<String>();
        var ids = new HashSet<String>();
        String cursor = "";
        long expected = -1;
        for (int page = 0; page < 10000; page++) {
            var data = tableRequest(token, path + (cursor.isEmpty() ? "" : "&page_token=" + CloudClient.encode(cursor)), body).path("data");
            if (!data.path("has_more").isBoolean()) throw new Problem(502, "飞书分页响应缺少结束标识");
            boolean more = data.path("has_more").asBoolean();
            if (data.path("total").isIntegralNumber()) {
                long total = data.path("total").asLong();
                if (total < 0 || (expected >= 0 && total != expected)) throw new Problem(502, "飞书数据在读取期间发生变化，请重新获取");
                expected = total;
            }
            var batch = new ArrayList<JsonNode>();
            var items = data.path("items");
            if (!items.isArray() && !(items.isMissingNode() || items.isNull())) throw new Problem(502, "飞书分页数据格式无效");
            for (var item : items) {
                String id = item.path(idField).asString("");
                if (id.isBlank() || id.length() > 128 || !ids.add(id)) throw new Problem(502, "飞书返回了空标识或重复数据，请重新获取");
                batch.add(item);
            }
            if (more && batch.isEmpty()) throw new Problem(502, "飞书分页提前返回空数据");
            consumer.accept(batch);
            if (!more) {
                if (expected >= 0 && ids.size() != expected) throw new Problem(502, "飞书记录数量与分页结果不一致，请重新获取");
                return;
            }
            cursor = data.path("page_token").asString("");
            if (cursor.isBlank() || !cursors.add(cursor)) throw new Problem(502, "飞书分页游标重复或缺失，已停止读取");
        }
        throw new Problem(502, "飞书分页数量超出单次处理范围，结果未提交");
    }

    private HttpRequest.Builder request(URI uri) {
        return HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(15)).header("Accept", "application/json");
    }

    private JsonNode send(HttpRequest request, String failure) {
        try {
            var response = http.send(request, HttpResponse.BodyHandlers.ofString());
            if (response.body().length() > 16_000_000) throw new Problem(502, "飞书单页响应过大");
            if (response.statusCode() == 429) throw new Problem(502, "飞书请求达到频率限制，请稍后重试");
            if (response.statusCode() >= 500) throw new Problem(502, "飞书服务暂时不可用，请稍后重试");
            if (response.statusCode() < 200 || response.statusCode() >= 300) throw new Problem(502, "飞书" + failure);
            var body = json.readTree(response.body());
            var code = body.path("code");
            if (!code.isIntegralNumber()) throw new Problem(502, "飞书返回的响应格式不符合预期");
            if (code.asInt() != 0) throw new Problem(502, "飞书" + failure + "（错误码 " + code.asInt() + "）");
            return body;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new Problem(503, "飞书连接测试已中断");
        } catch (IOException | JacksonException e) {
            throw new Problem(502, "飞书连接失败或响应无效，请检查服务网络");
        }
    }
}
