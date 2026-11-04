package com.qadiamond.backend.auth;

import com.qadiamond.backend.core.*;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.web.context.HttpSessionSecurityContextRepository;
import org.springframework.security.web.csrf.*;
import org.springframework.session.FindByIndexNameSessionRepository;
import org.springframework.session.Session;
import org.springframework.web.bind.annotation.*;
import jakarta.servlet.http.*;
import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import java.util.*;
import static com.qadiamond.backend.core.Db.*;

@RestController
@RequestMapping("/api/auth")
public class AuthController {
    private final Db db;private final Access access;private final PasswordEncoder passwords;private final CsrfTokenRepository csrf;
    private final FindByIndexNameSessionRepository<? extends Session> sessions;
    private final String dummy;
    public AuthController(Db db,Access access,PasswordEncoder passwords,CsrfTokenRepository csrf,FindByIndexNameSessionRepository<? extends Session> sessions) {
        this.db=db;this.access=access;this.passwords=passwords;this.csrf=csrf;this.sessions=sessions;this.dummy=passwords.encode(UUID.randomUUID().toString());
    }
    @GetMapping("/csrf") public Map<String,String> csrf(HttpServletRequest request) {
        var token=(CsrfToken)request.getAttribute(CsrfToken.class.getName());return Map.of("headerName",token.getHeaderName(),"token",token.getToken());
    }
    public record Login(@NotBlank @Size(max=32) String username,@NotBlank @Size(max=128) String password) { }
    @PostMapping("/login") public Map<String,Object> login(@Valid @RequestBody Login input,HttpServletRequest req,HttpServletResponse res) {
        var user=db.tx(()->{
            var row=db.one("SELECT * FROM qd_user WHERE username=? FOR UPDATE",input.username().trim());
            boolean match=passwords.matches(input.password(),row==null?dummy:str(row,"passwordHash"));
            if(row==null) return null;
            if(num(row,"lockedUntil")>now()||!bool(row,"enabled")) return null;
            if(!match) {
                long failures=num(row,"failedAttempts")+1;
                db.update("UPDATE qd_user SET failed_attempts=?,locked_until=? WHERE id=?",failures,failures>=5?now()+900_000:null,row.get("id"));return null;
            }
            if(num(row,"passwordExpiresAt")>0&&num(row,"passwordExpiresAt")<now()) return null;
            db.update("UPDATE qd_user SET failed_attempts=0,locked_until=NULL WHERE id=?",row.get("id"));return row;
        });
        if(user==null) throw new Problem(401,"登录失败：账号或密码不正确、已停用或暂时锁定");
        req.getSession(true);req.changeSessionId();
        var context=SecurityContextHolder.createEmptyContext();
        context.setAuthentication(UsernamePasswordAuthenticationToken.authenticated(new Identity(str(user,"id"),str(user,"username"),num(user,"authVersion")),null,List.of(new SimpleGrantedAuthority("ROLE_USER"))));
        SecurityContextHolder.setContext(context);new HttpSessionSecurityContextRepository().saveContext(context,req,res);csrf.saveToken(null,req,res);
        db.audit(str(user,"id"),"LOGIN",str(user,"id"));return access.publicUser(user);
    }
    @GetMapping("/me") public Map<String,Object> me() { return access.publicUser(access.user()); }
    public record ChangePassword(@NotBlank String oldPassword,@NotBlank @Size(min=12,max=72) String newPassword) { }
    @PostMapping("/password") public Map<String,String> password(@Valid @RequestBody ChangePassword input,HttpServletRequest req) {
        var user=access.user();
        if(!passwords.matches(input.oldPassword(),str(user,"passwordHash"))) throw new Problem(400,"当前密码不正确");
        if(input.newPassword().getBytes(java.nio.charset.StandardCharsets.UTF_8).length>72) throw new Problem(400,"新密码编码后不得超过 72 字节，请减少多字节字符");
        if(input.newPassword().equals(input.oldPassword())||!input.newPassword().matches("(?s).*[A-Za-z].*")||!input.newPassword().matches("(?s).*\\d.*")) throw new Problem(400,"新密码需包含字母和数字，且不能与旧密码相同");
        db.update("UPDATE qd_user SET password_hash=?,must_change_password=FALSE,password_expires_at=NULL,auth_version=auth_version+1,updated_at=? WHERE id=?",passwords.encode(input.newPassword()),now(),user.get("id"));
        revoke(str(user,"username"));if(req.getSession(false)!=null) req.getSession(false).invalidate();SecurityContextHolder.clearContext();
        db.audit(str(user,"id"),"CHANGE_PASSWORD",str(user,"id"));return Map.of("message","密码已修改，请重新登录");
    }
    @PostMapping("/logout") public Map<String,String> logout(HttpServletRequest req) {
        if(req.getSession(false)!=null) req.getSession(false).invalidate();SecurityContextHolder.clearContext();return Map.of("message","已退出登录");
    }
    public void revoke(String username) { sessions.findByPrincipalName(username).keySet().forEach(sessions::deleteById); }
}
