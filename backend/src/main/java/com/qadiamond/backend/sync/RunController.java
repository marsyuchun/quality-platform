package com.qadiamond.backend.sync;

import com.qadiamond.backend.auth.Access;
import com.qadiamond.backend.core.*;
import org.springframework.web.bind.annotation.*;
import java.util.*;
import static com.qadiamond.backend.core.Db.*;

@RestController @RequestMapping("/api/runs")
public class RunController {
    private final Db db;private final Access access;private final SyncEngine engine;
    public RunController(Db db,Access access,SyncEngine engine){this.db=db;this.access=access;this.engine=engine;}
    @GetMapping public Map<String,Object> list(@RequestParam String jobId,@RequestParam(defaultValue="") String status,@RequestParam(defaultValue="1") int page,@RequestParam(defaultValue="20") int pageSize) {
        var args=new ArrayList<Object>();args.add(jobId);String where=" WHERE r.job_id=?";
        if(!status.isBlank()){where+=" AND r.status=?";args.add(status);}
        if(!access.isAdmin()) {where+=" AND EXISTS (SELECT 1 FROM qd_run_project rp WHERE rp.run_id=r.id AND "+access.projectClause("rp.project_id",args)+")";}
        String columns=access.isAdmin()?"r.*":"r.id,r.job_id,r.batch_id,r.trigger_type,r.status,r.started_at,r.ended_at";
        return db.page("SELECT "+columns+" FROM qd_run r"+where+" ORDER BY r.started_at DESC,r.id DESC","SELECT COUNT(*) FROM qd_run r"+where,args,page,pageSize);
    }
    private Map<String,Object> checked(String id) {
        var run=db.require("SELECT * FROM qd_run WHERE id=?",id);
        if(!access.isAdmin()) {var args=new ArrayList<Object>();args.add(id);db.require("SELECT id FROM qd_run_project WHERE run_id=? AND "+access.projectClause("project_id",args),args.toArray());}
        return run;
    }
    @GetMapping("/{id}") public Map<String,Object> detail(@PathVariable String id,@RequestParam(defaultValue="1") int projectPage,@RequestParam(defaultValue="20") int pageSize) {
        var run=checked(id);boolean admin=access.isAdmin();var args=new ArrayList<Object>();args.add(id);String where=" WHERE run_id=?";
        if(!admin) where+=" AND "+access.projectClause("project_id",args);
        var projects=db.page("SELECT * FROM qd_run_project"+where+" ORDER BY project_name,id","SELECT COUNT(*) FROM qd_run_project"+where,args,projectPage,pageSize);
        var result=new LinkedHashMap<String,Object>();
        if(admin) {result.putAll(run);result.put("configSnapshot",db.object(str(run,"configSnapshot")));result.put("scopeSnapshot",db.object("{\"items\":"+str(run,"scopeSnapshot")+"}").get("items"));}
        else {
            for(String key:List.of("id","jobId","batchId","triggerType","startedAt","endedAt")) result.put(key,run.get(key));
            var totals=db.require("SELECT COALESCE(SUM(read_count),0) AS read_count,COALESCE(SUM(created_count),0) AS created_count,COALESCE(SUM(updated_count),0) AS updated_count,COALESCE(SUM(unchanged_count),0) AS unchanged_count,COALESCE(SUM(failed_count),0) AS failed_count"+" FROM qd_run_project"+where,args.toArray());result.putAll(totals);
            boolean stopped=db.count("SELECT COUNT(*) FROM qd_run_project"+where+" AND status='CANCELLED'",args.toArray())>0;
            result.put("status",Set.of("RUNNING","QUEUED","CANCELLING").contains(str(run,"status"))?str(run,"status"):stopped?"CANCELLED":num(totals,"failedCount")>0?"PARTIAL_FAILED":"SUCCESS");result.put("message","仅展示当前账号有权限的项目执行结果");
        }
        result.put("projects",projects);return result;
    }
    @GetMapping("/{id}/logs") public Map<String,Object> logs(@PathVariable String id,@RequestParam(defaultValue="1") int page,@RequestParam(defaultValue="50") int pageSize) {
        checked(id);var args=new ArrayList<Object>();args.add(id);String where=" WHERE run_id=?";if(!access.isAdmin()) where+=" AND "+access.projectClause("project_id",args);
        return db.page("SELECT id,project_id,logged_at,level_code,message FROM qd_run_log"+where+" ORDER BY logged_at,id","SELECT COUNT(*) FROM qd_run_log"+where,args,page,pageSize);
    }
    @PostMapping("/{id}/retry") public SyncEngine.Accepted retry(@PathVariable String id) {
        access.admin();var run=checked(id);if(!Set.of("FAILED","PARTIAL_FAILED","INTERRUPTED").contains(str(run,"status"))) throw new Problem(400,"仅失败或中断的执行支持重试");
        var projects=db.rows("SELECT project_id FROM qd_run_project WHERE run_id=? AND status='FAILED' AND project_id IS NOT NULL",id);Set<String> scope=new HashSet<>();projects.forEach(p->scope.add(str(p,"projectId")));
        var snapshot=db.object(str(run,"configSnapshot"));var current=db.require("SELECT * FROM qd_job WHERE id=?",run.get("jobId"));
        var active=db.one("SELECT setting_value FROM qd_setting WHERE setting_key='active-source'");
        if(active==null||!str(run,"sourceId").equals(str(active,"settingValue"))) throw new Problem(409,"当前数据源与原执行不一致，请切回原数据源后重试，或重新发起任务");
        // 以当前数据源与接入授权重新校验；保留原任务模式和选中范围，失败项目重新分页读取，写入保持幂等。
        for(String key:List.of("syncMode","pageSize","cronExpression","name","selectedProjects")) current.put(key,snapshot.get(key));
        db.audit(access.identity().id(),"RETRY_RUN",id);return engine.submit(List.of(current),"RETRY",id,scope);
    }
    @PostMapping("/{id}/cancel") public Map<String,Object> cancel(@PathVariable String id) {
        access.admin();checked(id);var result=engine.cancel(id);db.audit(access.identity().id(),"STOP_RUN",id);return result;
    }
}
