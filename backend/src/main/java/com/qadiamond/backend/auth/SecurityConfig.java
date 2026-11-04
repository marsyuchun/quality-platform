package com.qadiamond.backend.auth;

import com.qadiamond.backend.core.Db;
import org.springframework.context.annotation.*;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.context.SecurityContextHolderFilter;
import org.springframework.security.web.csrf.*;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.web.filter.OncePerRequestFilter;
import jakarta.servlet.*;
import jakarta.servlet.http.*;
import java.io.IOException;
import java.util.Set;
import static com.qadiamond.backend.core.Db.*;

@Configuration
public class SecurityConfig {
    @Bean PasswordEncoder passwords() { return new BCryptPasswordEncoder(12); }
    @Bean org.springframework.security.core.userdetails.UserDetailsService unusedPasswordLogin() {
        return username -> {throw new org.springframework.security.core.userdetails.UsernameNotFoundException("请使用平台登录接口");};
    }
    @Bean CsrfTokenRepository csrfRepository() { return new HttpSessionCsrfTokenRepository(); }
    @Bean SecurityFilterChain security(HttpSecurity http,Db db,CsrfTokenRepository csrf) throws Exception {
        http.csrf(c->c.csrfTokenRepository(csrf))
            .requestCache(c->c.disable()).formLogin(c->c.disable()).httpBasic(c->c.disable()).logout(c->c.disable())
            .authorizeHttpRequests(a->a.requestMatchers("/api/health","/actuator/health","/api/system/info","/api/auth/csrf","/api/auth/login","/error").permitAll().anyRequest().authenticated())
            .exceptionHandling(e->e.authenticationEntryPoint((req,res,error)->reply(res,401,"UNAUTHENTICATED","请先登录"))
                .accessDeniedHandler((req,res,error)->reply(res,403,"FORBIDDEN","请求校验失败或没有操作权限，请刷新页面后重试")))
            .addFilterAfter(new OncePerRequestFilter() {
                @Override protected void doFilterInternal(HttpServletRequest req,HttpServletResponse res,FilterChain chain) throws ServletException,IOException {
                    var auth=org.springframework.security.core.context.SecurityContextHolder.getContext().getAuthentication();
                    if(auth!=null&&auth.getPrincipal() instanceof Identity principal) {
                        var user=db.one("SELECT enabled,auth_version,must_change_password FROM qd_user WHERE id=?",principal.id());
                        if(user==null||!bool(user,"enabled")||num(user,"authVersion")!=principal.version()) {
                            if(req.getSession(false)!=null) req.getSession(false).invalidate();
                            org.springframework.security.core.context.SecurityContextHolder.clearContext();
                            reply(res,401,"SESSION_REVOKED","账号状态发生变化，请重新登录");return;
                        }
                        if(bool(user,"mustChangePassword")&&!Set.of("/api/auth/me","/api/auth/csrf","/api/auth/password","/api/auth/logout","/api/health").contains(req.getRequestURI())) {
                            reply(res,403,"PASSWORD_CHANGE_REQUIRED","请先修改初始密码");return;
                        }
                    }
                    chain.doFilter(req,res);
                }
            },SecurityContextHolderFilter.class);
        return http.build();
    }
    static void reply(HttpServletResponse res,int status,String code,String message) throws IOException {
        res.setStatus(status);res.setCharacterEncoding("UTF-8");res.setContentType("application/json;charset=UTF-8");
        res.getWriter().write("{\"code\":\""+code+"\",\"message\":\""+message+"\"}");
    }
}
