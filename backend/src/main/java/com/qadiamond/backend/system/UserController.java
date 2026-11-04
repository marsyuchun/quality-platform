package com.qadiamond.backend.system;

import com.qadiamond.backend.auth.*;
import com.qadiamond.backend.core.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.security.crypto.password.PasswordEncoder;
import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import java.util.*;
import static com.qadiamond.backend.core.Db.*;

@RestController @RequestMapping("/api")
public class UserController {
    private final Db db;private final Access access;private final PasswordEncoder passwords;private final AuthController auth;
    public UserController(Db db,Access access,PasswordEncoder passwords,AuthController auth) {this.db=db;this.access=access;this.passwords=passwords;this.auth=auth;}
    @GetMapping("/roles") public List<?> roles() {
        return List.of(Map.of("code","DEV","name","研发","description","查看授权项目的需求、任务与缺陷"),Map.of("code","QA","name","测试","description","查看授权项目的需求、任务与缺陷"),Map.of("code","PM","name","产品","description","查看授权项目的需求、任务与缺陷"));
    }
    @GetMapping("/users") public Map<String,Object> users(@RequestParam(defaultValue="") String q,@RequestParam(defaultValue="1") int page,@RequestParam(defaultValue="20") int pageSize) {
        access.admin();var result=new LinkedHashMap<>(db.page("SELECT * FROM qd_user WHERE username LIKE ? OR display_name LIKE ? ORDER BY created_at DESC","SELECT COUNT(*) FROM qd_user WHERE username LIKE ? OR display_name LIKE ?",List.of("%"+q+"%","%"+q+"%"),page,pageSize));
        @SuppressWarnings("unchecked") var items=(List<Map<String,Object>>)result.get("items");result.put("items",items.stream().map(access::publicUser).toList());return result;
    }
    public record NewUser(@NotBlank @Pattern(regexp="[A-Za-z][A-Za-z0-9_.-]{2,31}") String username,@NotBlank @Size(max=80) String displayName,@NotBlank String roleCode,boolean adminFlag,List<String> projectIds) { }
    @PostMapping("/users") public Map<String,String> create(@Valid @RequestBody NewUser input) {
        access.admin();validateRole(input.roleCode());String password=Bootstrap.randomPassword(),id=id();
        db.tx(()->{
            db.update("INSERT INTO qd_user(id,username,display_name,password_hash,role_code,admin_flag,password_expires_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",id,input.username(),input.displayName(),passwords.encode(password),input.roleCode(),input.adminFlag(),now()+86_400_000,now(),now());
            grants(id,input.projectIds());db.audit(access.identity().id(),"CREATE_USER",id);
        });return Map.of("id",id,"temporaryPassword",password,"message","临时密码有效期 24 小时，请单独保存并交付用户");
    }
    public record Permission(@NotBlank String roleCode,boolean adminFlag,List<String> projectIds) { }
    @PutMapping("/users/{id}/permissions") public Map<String,String> permissions(@PathVariable String id,@Valid @RequestBody Permission input) {
        access.admin();validateRole(input.roleCode());var user=db.tx(()->{
            lock();var row=db.require("SELECT * FROM qd_user WHERE id=? FOR UPDATE",id);lastAdmin(row,input.adminFlag(),bool(row,"enabled"));
            db.update("UPDATE qd_user SET role_code=?,admin_flag=?,auth_version=auth_version+1,updated_at=? WHERE id=?",input.roleCode(),input.adminFlag(),now(),id);grants(id,input.projectIds());db.audit(access.identity().id(),"SET_PERMISSIONS",id);return row;
        });auth.revoke(str(user,"username"));return Map.of("message","角色与项目权限已更新，原会话已失效");
    }
    public record Enabled(boolean enabled) { }
    @PutMapping("/users/{id}/enabled") public Map<String,String> enabled(@PathVariable String id,@RequestBody Enabled input) {
        access.admin();if(id.equals(access.identity().id())&&!input.enabled()) throw new Problem(400,"不能禁用当前登录账号");
        var user=db.tx(()->{
            lock();var row=db.require("SELECT * FROM qd_user WHERE id=? FOR UPDATE",id);lastAdmin(row,bool(row,"adminFlag"),input.enabled());
            db.update("UPDATE qd_user SET enabled=?,auth_version=auth_version+1,updated_at=? WHERE id=?",input.enabled(),now(),id);db.audit(access.identity().id(),input.enabled()?"ENABLE_USER":"DISABLE_USER",id);return row;
        });auth.revoke(str(user,"username"));return Map.of("message","账号状态已更新");
    }
    @PostMapping("/users/{id}/reset-password") public Map<String,String> reset(@PathVariable String id) {
        access.admin();if(id.equals(access.identity().id())) throw new Problem(400,"请在个人密码入口修改自己的密码");
        var user=db.require("SELECT * FROM qd_user WHERE id=?",id);String password=Bootstrap.randomPassword();
        db.update("UPDATE qd_user SET password_hash=?,must_change_password=TRUE,password_expires_at=?,failed_attempts=0,locked_until=NULL,auth_version=auth_version+1,updated_at=? WHERE id=?",passwords.encode(password),now()+86_400_000,now(),id);
        auth.revoke(str(user,"username"));db.audit(access.identity().id(),"RESET_PASSWORD",id);return Map.of("temporaryPassword",password,"message","原会话已失效，临时密码有效期 24 小时");
    }
    private void lock() { db.require("SELECT * FROM qd_setting WHERE setting_key='security-lock' FOR UPDATE"); }
    private void lastAdmin(Map<String,Object> user,boolean admin,boolean enabled) {
        if(bool(user,"adminFlag")&&bool(user,"enabled")&&(!admin||!enabled)&&db.count("SELECT COUNT(*) FROM qd_user WHERE admin_flag=TRUE AND enabled=TRUE")<=1) throw new Problem(400,"至少需要保留一名启用的系统管理员");
    }
    private void validateRole(String role) { if(!Set.of("DEV","QA","PM").contains(role)) throw new Problem(400,"角色必须为研发、测试或产品"); }
    private void grants(String user,List<String> projects) {
        if(projects==null) projects=List.of();if(projects.size()>2000) throw new Problem(400,"一次最多授权 2000 个项目");
        for(String id:new HashSet<>(projects)) db.require("SELECT id FROM qd_project WHERE id=?",id);
        db.update("DELETE FROM qd_user_project WHERE user_id=?",user);
        for(String id:new HashSet<>(projects)) db.update("INSERT INTO qd_user_project VALUES(?,?)",user,id);
    }
}
