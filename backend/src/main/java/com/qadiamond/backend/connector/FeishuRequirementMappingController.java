package com.qadiamond.backend.connector;

import com.qadiamond.backend.auth.Access;
import com.qadiamond.backend.core.Db;
import com.qadiamond.backend.core.Problem;
import com.qadiamond.backend.core.SecretVault;
import com.qadiamond.backend.sync.ExecutionLease;
import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import org.springframework.web.bind.annotation.*;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;

import static com.qadiamond.backend.core.Db.*;

@RestController
@RequestMapping("/api/connectors/feishu/requirement-mapping")
public class FeishuRequirementMappingController {
    public record Mapping(@NotBlank String sourceKey, @NotBlank String targetFieldId) {}
    public record Input(@NotBlank String connectorKey, @NotNull @PositiveOrZero Long revision,
                        @NotBlank String schemaHash, @NotNull @Size(max = 20) List<@NotNull @Valid Mapping> mappings) {}
    private record SourceField(String key, String label, String dataType, List<String> aliases) {}

    private static final List<SourceField> SOURCE_FIELDS = List.of(
        new SourceField("subject", "需求标题", "TEXT", List.of("需求标题", "需求名称", "标题", "名称")),
        new SourceField("serialNumber", "需求编号", "TEXT", List.of("需求编号", "编号")),
        new SourceField("projectName", "所属项目", "TEXT", List.of("所属项目", "项目名称", "项目")),
        new SourceField("sourceStatus", "需求状态", "TEXT", List.of("需求状态", "状态")),
        new SourceField("ownerName", "负责人", "TEXT", List.of("负责人", "需求负责人")),
        new SourceField("externalId", "云效唯一标识", "TEXT", List.of("云效唯一标识", "云效ID", "外部标识")),
        new SourceField("id", "平台需求标识", "TEXT", List.of("平台需求标识", "平台需求ID")),
        new SourceField("sourceModified", "云效修改时间", "TIMESTAMP", List.of("云效修改时间", "修改时间", "更新时间")),
        new SourceField("syncedAt", "平台同步时间", "TIMESTAMP", List.of("平台同步时间", "同步时间")),
        new SourceField("relationsSyncedAt", "关联同步时间", "TIMESTAMP", List.of("关联同步时间"))
    );
    private static final Set<Integer> WRITABLE_TYPES = Set.of(1, 2, 3, 4, 5, 7, 11, 13, 15, 17, 18, 21, 22, 23);

    private final Access access;
    private final Db db;
    private final SecretVault vault;
    private final FeishuClient feishu;
    private final ExecutionLease leases;

    FeishuRequirementMappingController(Access access, Db db, SecretVault vault, FeishuClient feishu, ExecutionLease leases) {
        this.access = access;
        this.db = db;
        this.vault = vault;
        this.feishu = feishu;
        this.leases = leases;
    }

    @GetMapping
    public Map<String, Object> get(@RequestParam(defaultValue = "feishu-read") String connectorKey) {
        access.admin();
        return db.tx(() -> response(connectorKey, configuration(connectorKey, true), schema(connectorKey, false)));
    }

    @PostMapping("/schema")
    public Map<String, Object> refresh(@RequestParam(defaultValue = "feishu-read") String connectorKey) {
        access.admin();
        var config = configuration(connectorKey, false);
        if (!configured(config)) throw new Problem(400, "请选择已配置为多维表格的飞书连接器");
        String lock = "feishu-schema-" + connectorKey, owner = leases.acquire(lock);
        if (owner == null) throw new Problem(409, "正在获取表结构，请稍后刷新");
        try {
            String token = feishu.accessToken(str(config, "appId"), vault.decrypt(str(config, "credentialCipher")));
            var fields = feishu.fields(token, str(config, "documentToken"), str(config, "tableId"),
                () -> leases.guard(lock, owner, () -> { requireCurrent(connectorKey, config); return null; }));
            String json = db.json(Map.of("fields", fields)), hash = hash(json);
            return leases.guard(lock, owner, () -> {
                requireCurrent(connectorKey, config);
                var previous = schema(connectorKey, true);
                String mappings = previous != null && sameTarget(previous, config)
                    ? str(previous, "mappingJson") : db.json(Map.of("mappings", List.of()));
                if (previous == null) {
                    db.update("""
                        INSERT INTO qd_feishu_requirement_mapping
                        (connector_key,connector_revision,app_id,document_token,table_id,schema_json,schema_hash,mapping_json,revision,fetched_at)
                        VALUES(?,?,?,?,?,?,?,?,1,?)
                        """, connectorKey, num(config, "version"), config.get("appId"), config.get("documentToken"),
                        config.get("tableId"), json, hash, mappings, now());
                } else {
                    db.update("""
                        UPDATE qd_feishu_requirement_mapping SET connector_revision=?,app_id=?,document_token=?,table_id=?,
                        schema_json=?,schema_hash=?,mapping_json=?,revision=revision+1,fetched_at=? WHERE connector_key=?
                        """, num(config, "version"), config.get("appId"), config.get("documentToken"), config.get("tableId"),
                        json, hash, mappings, now(), connectorKey);
                }
                db.audit(access.identity().id(), "READ_FEISHU_REQUIREMENT_SCHEMA", connectorKey);
                return response(connectorKey, config, schema(connectorKey, false));
            });
        } finally {
            leases.release(lock, owner);
        }
    }

    @PutMapping
    public Map<String, Object> save(@Valid @RequestBody Input input) {
        access.admin();
        return db.tx(() -> {
            var config = configuration(input.connectorKey(), true);
            var row = schema(input.connectorKey(), true);
            if (row == null || !configured(config)) throw new Problem(400, "请先获取目标多维表格结构");
            if (!sameTarget(row, config) || num(row, "connectorRevision") != num(config, "version")
                || num(row, "revision") != input.revision() || !str(row, "schemaHash").equals(input.schemaHash())) {
                throw new Problem(409, "连接器、表结构或映射已变更，请刷新后重试");
            }
            var targets = targetFields(row);
            var sources = new HashSet<String>();
            var targetIds = new HashSet<String>();
            for (Mapping mapping : input.mappings()) {
                if (SOURCE_FIELDS.stream().noneMatch(field -> field.key().equals(mapping.sourceKey()))) {
                    throw new Problem(400, "平台需求字段不存在");
                }
                var target = targets.stream().filter(field -> mapping.targetFieldId().equals(field.get("fieldId")))
                    .findFirst().orElseThrow(() -> new Problem(400, "目标字段已不存在，请重新获取表结构"));
                if (!bool(target, "writable")) throw new Problem(400, "只读字段不能作为写入目标");
                if (!sources.add(mapping.sourceKey()) || !targetIds.add(mapping.targetFieldId())) {
                    throw new Problem(400, "来源字段或目标字段存在重复映射");
                }
            }
            db.update("UPDATE qd_feishu_requirement_mapping SET mapping_json=?,revision=revision+1 WHERE connector_key=?",
                db.json(Map.of("mappings", input.mappings())), input.connectorKey());
            db.audit(access.identity().id(), "SAVE_FEISHU_REQUIREMENT_MAPPING", input.connectorKey());
            return response(input.connectorKey(), config, schema(input.connectorKey(), false));
        });
    }

    private Map<String, Object> response(String key, Map<String, Object> config, Map<String, Object> row) {
        boolean stale = row != null && (!sameTarget(row, config) || num(row, "connectorRevision") != num(config, "version"));
        boolean loaded = configured(config) && row != null && !stale;
        var result = new LinkedHashMap<String, Object>();
        result.put("connectorKey", key);
        result.put("connectorRevision", num(config, "version"));
        result.put("configured", configured(config));
        result.put("loaded", loaded);
        result.put("stale", stale);
        result.put("tableId", str(config, "tableId"));
        result.put("documentToken", str(config, "documentToken"));
        result.put("sourceFields", SOURCE_FIELDS.stream().map(field ->
            Map.of("key", field.key(), "label", field.label(), "dataType", field.dataType())).toList());
        result.put("revision", row == null ? 0 : num(row, "revision"));
        result.put("targetFields", loaded ? targetFields(row) : List.of());
        result.put("mappings", loaded ? entries(str(row, "mappingJson"), "mappings") : List.of());
        result.put("suggestions", loaded ? suggestions(targetFields(row)) : List.of());
        if (loaded) {
            result.put("schemaHash", row.get("schemaHash"));
            result.put("fetchedAt", row.get("fetchedAt"));
        }
        return result;
    }

    private List<Map<String, Object>> targetFields(Map<String, Object> row) {
        return entries(str(row, "schemaJson"), "fields").stream().map(field -> {
            var result = new LinkedHashMap<String, Object>();
            result.put("fieldId", str(field, "field_id"));
            result.put("name", str(field, "field_name"));
            result.put("type", num(field, "type"));
            result.put("uiType", str(field, "ui_type"));
            result.put("writable", WRITABLE_TYPES.contains((int) num(field, "type")));
            result.put("property", field.getOrDefault("property", Map.of()));
            return (Map<String, Object>) result;
        }).toList();
    }

    private List<Mapping> suggestions(List<Map<String, Object>> targets) {
        var result = new ArrayList<Mapping>();
        var used = new HashSet<String>();
        for (SourceField source : SOURCE_FIELDS) {
            var aliases = source.aliases().stream().map(this::normalize).toList();
            var matches = targets.stream().filter(field -> bool(field, "writable")
                && (aliases.contains(normalize(str(field, "name"))) || source.key().equalsIgnoreCase(str(field, "name")))).toList();
            if (matches.size() == 1 && used.add(str(matches.get(0), "fieldId"))) {
                result.add(new Mapping(source.key(), str(matches.get(0), "fieldId")));
            }
        }
        return result;
    }

    private String normalize(String value) {
        return value.strip().toLowerCase(Locale.ROOT).replaceAll("[\\s_（）()\\-]", "");
    }

    @SuppressWarnings("unchecked")
    private List<Map<String, Object>> entries(String json, String key) {
        return (List<Map<String, Object>>) db.object(json).get(key);
    }

    private Map<String, Object> configuration(String key, boolean lock) {
        if (!Set.of("feishu-read", "feishu-write").contains(key)) throw new Problem(400, "飞书连接器无效");
        return db.require("SELECT * FROM qd_connector WHERE connector_key=?" + (lock ? " FOR UPDATE" : ""), key);
    }

    private Map<String, Object> schema(String key, boolean lock) {
        return db.one("SELECT * FROM qd_feishu_requirement_mapping WHERE connector_key=?" + (lock ? " FOR UPDATE" : ""), key);
    }

    private void requireCurrent(String key, Map<String, Object> expected) {
        if (num(configuration(key, true), "version") != num(expected, "version")) throw new Problem(409, "飞书连接器已变更，请重新获取表结构");
    }

    private boolean configured(Map<String, Object> config) {
        return !str(config, "credentialCipher").isEmpty() && str(config, "tableType").equals("BITABLE");
    }

    private boolean sameTarget(Map<String, Object> row, Map<String, Object> config) {
        return List.of("appId", "documentToken", "tableId").stream().allMatch(field -> str(row, field).equals(str(config, field)));
    }

    private String hash(String value) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (java.security.NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }
}
