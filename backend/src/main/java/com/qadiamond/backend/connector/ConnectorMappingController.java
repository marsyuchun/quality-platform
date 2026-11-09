package com.qadiamond.backend.connector;

import com.qadiamond.backend.auth.Access;
import com.qadiamond.backend.core.Db;
import com.qadiamond.backend.core.Problem;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.PositiveOrZero;
import jakarta.validation.constraints.Size;
import org.springframework.web.bind.annotation.*;

import java.util.HashSet;
import java.util.List;
import java.util.Map;

import static com.qadiamond.backend.core.Db.*;

@RestController
@RequestMapping("/api/connector-mappings/{provider:yunxiao|feishu}")
public class ConnectorMappingController {
    private static final String LABEL = "[^\\p{Cntrl}]{1,128}";
    private final Db db;
    private final Access access;

    ConnectorMappingController(Db db, Access access) {
        this.db = db;
        this.access = access;
    }

    public record Field(@NotBlank @Pattern(regexp = LABEL) String source,
                        @NotBlank @Pattern(regexp = LABEL) String target) {}

    public record Input(@NotBlank @Pattern(regexp = LABEL) String name,
                        @NotBlank @Pattern(regexp = LABEL) String sourceObject,
                        @NotBlank @Pattern(regexp = LABEL) String targetObject,
                        @NotNull @Size(min = 1, max = 40) List<@NotNull @Valid Field> fields,
                        @PositiveOrZero Long revision) {}

    @GetMapping
    public Map<String, Object> list(@PathVariable String provider, @RequestParam(defaultValue = "1") int page) {
        access.admin();
        return db.tx(() -> {
            int size = 20;
            long total = db.count("SELECT COUNT(*) FROM qd_connector_mapping WHERE provider=?", provider);
            long lastPage = Math.max(1, (total + size - 1) / size);
            int current = (int) Math.min(Math.max(1, page), lastPage);
            var rows = db.rows("""
                SELECT * FROM qd_connector_mapping WHERE provider=? ORDER BY updated_at DESC,id LIMIT ? OFFSET ?
                """, provider, size, (long) (current - 1) * size);
            return Map.of("items", rows.stream().map(this::publicMapping).toList(), "total", total, "page", current);
        });
    }

    @PostMapping
    public Map<String, Object> create(@PathVariable String provider, @Valid @RequestBody Input input) {
        access.admin();
        String mappingId = id(), fields = fieldsJson(input.fields());
        return db.tx(() -> {
            db.update("""
                INSERT INTO qd_connector_mapping (id,provider,name,source_object,target_object,fields_json,updated_at)
                VALUES (?,?,?,?,?,?,?)
                """, mappingId, provider, input.name().strip(), input.sourceObject().strip(), input.targetObject().strip(), fields, now());
            db.audit(access.identity().id(), "CREATE_CONNECTOR_MAPPING", mappingId);
            return publicMapping(mapping(provider, mappingId));
        });
    }

    @PutMapping("/{id}")
    public Map<String, Object> update(@PathVariable String provider, @PathVariable("id") String mappingId,
                                      @Valid @RequestBody Input input) {
        access.admin();
        if (input.revision() == null) throw new Problem(400, "请提供映射表配置版本");
        String fields = fieldsJson(input.fields());
        return db.tx(() -> {
            int changed = db.update("""
                UPDATE qd_connector_mapping SET name=?, source_object=?, target_object=?, fields_json=?,
                updated_at=?, revision=revision+1 WHERE id=? AND provider=? AND revision=?
                """, input.name().strip(), input.sourceObject().strip(), input.targetObject().strip(), fields, now(),
                mappingId, provider, input.revision());
            requireChanged(changed, provider, mappingId);
            db.audit(access.identity().id(), "UPDATE_CONNECTOR_MAPPING", mappingId);
            return publicMapping(mapping(provider, mappingId));
        });
    }

    @DeleteMapping("/{id}")
    public Map<String, String> delete(@PathVariable String provider, @PathVariable("id") String mappingId,
                                      @RequestParam long revision) {
        access.admin();
        db.tx(() -> {
            int changed = db.update("DELETE FROM qd_connector_mapping WHERE id=? AND provider=? AND revision=?",
                mappingId, provider, revision);
            requireChanged(changed, provider, mappingId);
            db.audit(access.identity().id(), "DELETE_CONNECTOR_MAPPING", mappingId);
        });
        return Map.of("message", "映射表已删除");
    }

    private String fieldsJson(List<Field> fields) {
        var normalized = fields.stream().map(field -> new Field(field.source().strip(), field.target().strip())).toList();
        var targets = new HashSet<String>();
        for (Field field : normalized) {
            if (!targets.add(field.target())) throw new Problem(400, "同一目标字段只能配置一次");
        }
        return db.json(Map.of("fields", normalized));
    }

    private Map<String, Object> mapping(String provider, String mappingId) {
        return db.require("SELECT * FROM qd_connector_mapping WHERE id=? AND provider=?", mappingId, provider);
    }

    private void requireChanged(int changed, String provider, String mappingId) {
        if (changed == 0) {
            mapping(provider, mappingId);
            throw new Problem(409, "映射表已变更，请刷新后重试");
        }
    }

    private Map<String, Object> publicMapping(Map<String, Object> row) {
        return Map.of("id", row.get("id"), "name", row.get("name"), "sourceObject", row.get("sourceObject"),
            "targetObject", row.get("targetObject"), "fields", db.object(str(row, "fieldsJson")).get("fields"),
            "revision", num(row, "revision"), "updatedAt", num(row, "updatedAt"));
    }
}
