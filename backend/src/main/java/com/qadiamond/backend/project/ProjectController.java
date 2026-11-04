package com.qadiamond.backend.project;

import com.qadiamond.backend.core.*;
import com.qadiamond.backend.auth.Access;
import org.springframework.web.bind.annotation.*;
import java.util.*;
import static com.qadiamond.backend.core.Db.*;

@RestController @RequestMapping("/api/projects")
public class ProjectController {
    private final Db db;private final Access access;private final ProjectMapper mapper;
    public ProjectController(Db db,Access access,ProjectMapper mapper) {this.db=db;this.access=access;this.mapper=mapper;}
    @GetMapping public Map<String,Object> list(@RequestParam(defaultValue="") String q,@RequestParam(required=false) Boolean onboarded,@RequestParam(defaultValue="1") int page,@RequestParam(defaultValue="20") int pageSize) {
        var args=new ArrayList<Object>();String where=" WHERE "+access.projectClause("p.id",args);
        where+=" AND p.source_id=(SELECT setting_value FROM qd_setting WHERE setting_key='active-source') AND (p.name LIKE ? OR p.code LIKE ?)";args.add("%"+q+"%");args.add("%"+q+"%");
        if(onboarded!=null) {where+=" AND p.pipeline_enabled=?";args.add(onboarded);}
        return db.page("SELECT p.*,(SELECT watermark FROM qd_checkpoint c WHERE c.project_id=p.id AND c.data_type='REQUIREMENT') AS requirement_watermark FROM qd_project p"+where+" ORDER BY p.name,p.id","SELECT COUNT(*) FROM qd_project p"+where,args,page,pageSize);
    }
    public record Onboarding(boolean enabled) { }
    @PutMapping("/{id}/onboarding") public Map<String,String> onboarding(@PathVariable String id,@RequestBody Onboarding input) {
        access.admin();db.tx(()->{
            db.require("SELECT id FROM qd_project WHERE id=? FOR UPDATE",id);Project project=mapper.selectById(id);
            if(input.enabled()&&!Boolean.TRUE.equals(project.available)) throw new Problem(400,"云效项目不可访问，无法接入流水线");
            if(!Objects.equals(project.pipelineEnabled,input.enabled())) {
                project.pipelineEnabled=input.enabled();project.onboardingVersion=project.onboardingVersion+1;project.onboardedAt=now();mapper.updateById(project);
                db.audit(access.identity().id(),input.enabled()?"ONBOARD_PROJECT":"OFFBOARD_PROJECT",id);
            }
        });return Map.of("message",input.enabled()?"已接入，下一次同步将自动建立完整基线":"已取消接入，后续任务将跳过此项目");
    }
}
