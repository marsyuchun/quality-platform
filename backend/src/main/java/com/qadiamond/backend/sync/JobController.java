package com.qadiamond.backend.sync;

import com.qadiamond.backend.auth.Access;
import com.qadiamond.backend.core.*;
import org.springframework.web.bind.annotation.*;
import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import java.util.*;
import static com.qadiamond.backend.core.Db.*;

@RestController @RequestMapping("/api/jobs")
public class JobController {
    private final Db db;private final Access access;private final SyncEngine engine;private final JobService service;
    public JobController(Db db,Access access,SyncEngine engine,JobService service){this.db=db;this.access=access;this.engine=engine;this.service=service;}
    @GetMapping public List<Map<String,Object>> jobs() {
        boolean admin=access.isAdmin();var rows=db.rows("SELECT * FROM qd_job ORDER BY CASE kind WHEN 'PROJECT' THEN 1 WHEN 'REQUIREMENT' THEN 2 ELSE 3 END");
        for(var row:rows) {
            row.put("selectedProjects",db.strings(str(row,"selectedProjects")));row.put("nextTimes",bool(row,"enabled")?JobService.preview(str(row,"cronExpression")):List.of());
            if(admin) {
                row.put("latestRun",db.one("SELECT id,status,started_at,ended_at,message,read_count,failed_count FROM qd_run WHERE job_id=? ORDER BY started_at DESC,id DESC LIMIT 1",row.get("id")));
                row.put("activeRun",db.one("SELECT id,status,started_at,batch_id FROM qd_run WHERE job_id=? AND status IN ('QUEUED','RUNNING','CANCELLING') ORDER BY started_at,id LIMIT 1",row.get("id")));
            } else {row.remove("selectedProjects");row.put("latestRun",null);row.put("activeRun",null);}
        }return rows;
    }
    @PostMapping("/cron-preview") public Map<String,Object> preview(@RequestBody Map<String,String> input) {access.admin();return Map.of("times",JobService.preview(input.get("expression")),"timezone","Asia/Shanghai");}
    public record Configure(@NotBlank @Size(max=128) String name,@NotBlank String syncMode,List<String> selectedProjects,@NotBlank @Size(max=120) String cronExpression,boolean enabled,@Min(1) @Max(200) int pageSize) { }
    @PutMapping("/{id}") public Map<String,String> configure(@PathVariable String id,@Valid @RequestBody Configure input) throws Exception {
        access.admin();JobService.preview(input.cronExpression());var job=db.require("SELECT * FROM qd_job WHERE id=?",id);
        if(!Set.of("SELECTED","FULL","INCREMENTAL").contains(input.syncMode())) throw new Problem(400,"同步类型无效");
        var selected=input.selectedProjects()==null?List.<String>of():new ArrayList<>(new LinkedHashSet<>(input.selectedProjects()));
        if(selected.size()>2000) throw new Problem(400,"一次最多选择 2000 个项目");
        if(input.syncMode().equals("SELECTED")&&!str(job,"kind").equals("PROJECT")) {
            if(selected.isEmpty()) throw new Problem(400,"请选择至少一个已接入项目");
            for(String project:selected) db.require("SELECT id FROM qd_project WHERE id=? AND pipeline_enabled=TRUE AND available=TRUE AND source_id=(SELECT setting_value FROM qd_setting WHERE setting_key='active-source')",project);
        }
        db.update("UPDATE qd_job SET name=?,sync_mode=?,selected_projects=?,cron_expression=?,enabled=?,page_size=?,config_version=config_version+1,updated_at=? WHERE id=?",input.name(),input.syncMode(),db.json(selected),input.cronExpression().trim(),input.enabled(),input.pageSize(),now(),id);
        service.refreshSchedules();db.audit(access.identity().id(),"CONFIGURE_JOB",id);return Map.of("message","任务配置已保存，调度已更新");
    }
    @PostMapping("/{id}/run") public SyncEngine.Accepted run(@PathVariable String id) {access.admin();db.audit(access.identity().id(),"RUN_JOB",id);return engine.submit(List.of(db.require("SELECT * FROM qd_job WHERE id=?",id)),"MANUAL",null,null);}
    @PostMapping("/scan") public SyncEngine.Accepted scan() {access.admin();db.audit(access.identity().id(),"SCAN_ALL_JOBS","all");return engine.submit(service.orderedEnabled(null),"MANUAL",null,null);}
}
