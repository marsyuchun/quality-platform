package com.qadiamond.backend.project;

import com.qadiamond.backend.auth.Access;
import com.qadiamond.backend.core.*;
import org.springframework.web.bind.annotation.*;
import java.util.*;
import static com.qadiamond.backend.core.Db.*;

@RestController @RequestMapping("/api/requirements")
public class RequirementController {
    private final Db db;private final Access access;
    public RequirementController(Db db,Access access){this.db=db;this.access=access;}
    @GetMapping public Map<String,Object> list(@RequestParam(defaultValue="") String projectId,@RequestParam(defaultValue="") String q,@RequestParam(defaultValue="") String status,@RequestParam(defaultValue="1") int page,@RequestParam(defaultValue="20") int pageSize) {
        var args=new ArrayList<Object>();String where=" WHERE w.category='Req' AND "+access.projectClause("w.project_id",args)+" AND p.pipeline_enabled=TRUE AND p.source_id=(SELECT setting_value FROM qd_setting WHERE setting_key='active-source')";
        if(!projectId.isBlank()){where+=" AND w.project_id=?";args.add(projectId);}
        if(!status.isBlank()){where+=" AND w.source_status=?";args.add(status);}
        where+=" AND (w.subject LIKE ? OR w.serial_number LIKE ?)";args.add("%"+q+"%");args.add("%"+q+"%");
        return db.page("SELECT w.*,p.name AS project_name FROM qd_workitem w JOIN qd_project p ON p.id=w.project_id"+where+" ORDER BY w.source_modified DESC,w.id","SELECT COUNT(*) FROM qd_workitem w JOIN qd_project p ON p.id=w.project_id"+where,args,page,pageSize);
    }
    @GetMapping("/{id}") public Map<String,Object> detail(@PathVariable String id) {
        var item=db.require("SELECT w.*,p.name AS project_name FROM qd_workitem w JOIN qd_project p ON p.id=w.project_id WHERE w.id=? AND w.category='Req'",id);access.project(str(item,"projectId"));
        var args=new ArrayList<Object>();args.add(id);String clause=access.projectClause("w.project_id",args);
        item.put("related",db.rows("SELECT w.*,r.relation_type,p.name AS project_name FROM qd_relation r JOIN qd_workitem w ON w.id=r.target_id JOIN qd_project p ON p.id=w.project_id WHERE r.requirement_id=? AND "+clause+" ORDER BY w.category,w.serial_number",args.toArray()));
        return item;
    }
}
