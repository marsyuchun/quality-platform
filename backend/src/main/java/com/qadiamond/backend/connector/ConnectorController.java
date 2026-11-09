package com.qadiamond.backend.connector;

import com.qadiamond.backend.auth.Access;
import com.qadiamond.backend.cloud.CloudClient;
import com.qadiamond.backend.cloud.SourceService;
import com.qadiamond.backend.core.Db;
import com.qadiamond.backend.core.Problem;
import com.qadiamond.backend.core.SecretVault;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.PositiveOrZero;
import jakarta.validation.constraints.Size;
import org.springframework.web.bind.annotation.*;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static com.qadiamond.backend.core.Db.*;

@RestController
@RequestMapping("/api/connectors")
public class ConnectorController {
    private static final String YUNXIAO_WRITE = "yunxiao-write";
    private static final Set<String> FEISHU_KEYS = Set.of("feishu-read", "feishu-write");
    private static final String IDENTIFIER = "[A-Za-z0-9_-]{1,128}";

    private final Access access;
    private final Db db;
    private final SecretVault vault;
    private final SourceService sources;
    private final CloudClient cloud;
    private final FeishuClient feishu;

    ConnectorController(Access access, Db db, SecretVault vault, SourceService sources, CloudClient cloud, FeishuClient feishu) {
        this.access = access;
        this.db = db;
        this.vault = vault;
        this.sources = sources;
        this.cloud = cloud;
        this.feishu = feishu;
    }

    @GetMapping("/{key}")
    public Map<String, Object> get(@PathVariable String key) {
        access.admin();
        return publicConfig(key, connector(key));
    }

    public record YunxiaoInput(@NotBlank @Size(max = 36) String sourceId, @Size(max = 4096) String token,
                               @NotNull @PositiveOrZero Long revision) {}
    public record FeishuInput(@NotBlank @Pattern(regexp = IDENTIFIER) String appId, @Size(max = 4096) String appSecret,
                              @NotBlank @Pattern(regexp = "SHEET|BITABLE") String tableType,
                              @NotBlank @Pattern(regexp = IDENTIFIER) String documentToken,
                              @NotBlank @Pattern(regexp = IDENTIFIER) String tableId,
                              @NotNull @PositiveOrZero Long revision) {}

    @PutMapping("/yunxiao-write")
    public Map<String, Object> saveYunxiao(@Valid @RequestBody YunxiaoInput input) {
        access.admin();
        var source = sources.active();
        if (source == null) throw new Problem(400, "请先保存云效读取连接器配置");
        if (!input.sourceId().equals(str(source, "id"))) throw new Problem(409, "云效数据源已变更，请刷新后重新配置");

        var row = connector(YUNXIAO_WRITE);
        requireRevision(row, input.revision());
        String cipher = credential(input.token(), row, input.sourceId().equals(str(row, "sourceId")), "写入令牌");
        save(YUNXIAO_WRITE, """
            UPDATE qd_connector SET source_id=?, credential_cipher=?, version=version+1, verified_at=NULL
            WHERE connector_key=? AND version=?
            """, input.sourceId(), cipher, YUNXIAO_WRITE, input.revision());
        return publicConfig(YUNXIAO_WRITE, connector(YUNXIAO_WRITE));
    }

    @PutMapping("/{key:feishu-read|feishu-write}")
    public Map<String, Object> saveFeishu(@PathVariable String key, @Valid @RequestBody FeishuInput input) {
        access.admin();
        var row = connector(key);
        requireRevision(row, input.revision());
        String cipher = credential(input.appSecret(), row, input.appId().equals(str(row, "appId")), "应用密钥");
        save(key, """
            UPDATE qd_connector SET app_id=?, table_type=?, document_token=?, table_id=?, credential_cipher=?,
            version=version+1, verified_at=NULL WHERE connector_key=? AND version=?
            """, input.appId(), input.tableType(), input.documentToken(), input.tableId(), cipher, key, input.revision());
        return publicConfig(key, connector(key));
    }

    @PostMapping("/{key}/verify")
    public Map<String, Object> verify(@PathVariable String key) {
        access.admin();
        var row = connector(key);
        String cipher = str(row, "credentialCipher");
        if (cipher.isEmpty()) throw new Problem(400, "请先保存连接器配置");
        boolean yunxiao = key.equals(YUNXIAO_WRITE);
        var source = yunxiao ? sources.active() : null;
        if (yunxiao && (source == null || !str(source, "id").equals(str(row, "sourceId")))) {
            throw new Problem(400, "请为当前云效数据源保存写入令牌");
        }
        long version = num(row, "version");
        try {
            String secret = vault.decrypt(cipher);
            if (yunxiao) {
                var writeSource = new CloudClient.Source(str(source, "id"), str(source, "edition"), str(source, "baseUrl"),
                    str(source, "organizationId"), num(source, "configVersion"), secret);
                cloud.projects(writeSource, 1, 1);
            } else {
                feishu.verify(str(row, "appId"), secret, str(row, "tableType"), str(row, "documentToken"), str(row, "tableId"));
            }
        } catch (Problem e) {
            db.update("UPDATE qd_connector SET verified_at=NULL WHERE connector_key=? AND version=?", key, version);
            throw e;
        }
        if (db.update("UPDATE qd_connector SET verified_at=? WHERE connector_key=? AND version=?", now(), key, version) == 0) {
            throw new Problem(409, "测试期间连接器配置已变更，请重新测试");
        }
        var latest = connector(key);
        var result = publicConfig(key, latest);
        if (num(latest, "version") != version || !bool(result, "configured")) {
            throw new Problem(409, "测试期间连接器配置已变更，请重新测试");
        }
        result.put("message", yunxiao ? "写入令牌可访问云效项目，写入权限请在云效核对" : "飞书应用可访问指定表格");
        return result;
    }

    private Map<String, Object> connector(String key) {
        if (!key.equals(YUNXIAO_WRITE) && !FEISHU_KEYS.contains(key)) throw new Problem(404, "连接器不存在");
        return db.require("SELECT * FROM qd_connector WHERE connector_key=?", key);
    }

    private Map<String, Object> publicConfig(String key, Map<String, Object> row) {
        var result = new LinkedHashMap<String, Object>();
        boolean configured = !str(row, "credentialCipher").isEmpty();
        if (key.equals(YUNXIAO_WRITE)) {
            var source = sources.publicConfig();
            result.put("sourceConfigured", source.get("configured"));
            result.put("sourceId", str(source, "id"));
            for (String field : List.of("edition", "baseUrl", "organizationId")) result.put(field, source.get(field));
            configured &= str(row, "sourceId").equals(str(source, "id"));
        } else {
            for (String field : List.of("appId", "tableType", "documentToken", "tableId")) result.put(field, str(row, field));
        }
        result.put("configured", configured);
        result.put("revision", num(row, "version"));
        result.put("verified", configured && row.get("verifiedAt") != null);
        result.put("verifiedAt", configured ? row.get("verifiedAt") : null);
        return result;
    }

    private String credential(String value, Map<String, Object> row, boolean sameTarget, String label) {
        String secret = value == null ? "" : value.trim();
        if (!secret.isEmpty()) {
            if (secret.contains("\r") || secret.contains("\n")) throw new Problem(400, label + "格式无效");
            return vault.encrypt(secret);
        }
        String existing = str(row, "credentialCipher");
        if (!sameTarget || existing.isEmpty()) throw new Problem(400, "请填写" + label);
        return existing;
    }

    private void requireRevision(Map<String, Object> row, long revision) {
        if (num(row, "version") != revision) throw new Problem(409, "连接器配置已变更，请刷新后重试");
    }

    private void save(String key, String sql, Object... args) {
        db.tx(() -> {
            if (db.update(sql, args) == 0) throw new Problem(409, "连接器配置已变更，请刷新后重试");
            db.audit(access.identity().id(), "SAVE_CONNECTOR", key);
        });
    }
}
