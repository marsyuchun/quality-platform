package com.qadiamond.backend.auth;

import com.qadiamond.backend.core.*;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.stereotype.Component;
import java.util.*;
import static com.qadiamond.backend.core.Db.*;

@Component
public class Access {
    private final Db db;
    public Access(Db db) { this.db=db; }
    public Identity identity() {
        var auth=SecurityContextHolder.getContext().getAuthentication();
        if(auth==null||!(auth.getPrincipal() instanceof Identity identity)) throw new Problem(401,"请先登录");
        return identity;
    }
    public Map<String,Object> user() { return db.require("SELECT * FROM qd_user WHERE id=?",identity().id()); }
    public boolean isAdmin() { return bool(user(),"adminFlag"); }
    public void admin() { if(!isAdmin()) throw new Problem(403,"此操作需要系统管理权限"); }
    public String projectClause(String column,List<Object> args) {
        if(isAdmin()) return "1=1";
        args.add(identity().id());return column+" IN (SELECT project_id FROM qd_user_project WHERE user_id=?)";
    }
    public void project(String id) {
        var args=new ArrayList<Object>();args.add(id);String clause=projectClause("id",args);
        db.require("SELECT id FROM qd_project WHERE id=? AND "+clause,args.toArray());
    }
    public Map<String,Object> publicUser(Map<String,Object> row) {
        var result=new LinkedHashMap<String,Object>();
        for(String key:List.of("id","username","displayName","roleCode","adminFlag","enabled","mustChangePassword","createdAt")) result.put(key,row.get(key));
        result.put("projectIds",db.rows("SELECT project_id FROM qd_user_project WHERE user_id=?",row.get("id")).stream().map(r->r.get("projectId")).toList());
        return result;
    }
}
