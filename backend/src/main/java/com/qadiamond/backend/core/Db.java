package com.qadiamond.backend.core;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.transaction.PlatformTransactionManager;
import tools.jackson.databind.ObjectMapper;
import java.util.*;
import java.util.function.Supplier;

@Component
public class Db {
    public final JdbcTemplate jdbc;
    private final TransactionTemplate transaction;
    private final ObjectMapper json;
    public Db(JdbcTemplate jdbc, PlatformTransactionManager manager, ObjectMapper json) {
        this.jdbc = jdbc; this.transaction = new TransactionTemplate(manager); this.json = json;
    }
    public static String id() { return UUID.randomUUID().toString(); }
    public static long now() { return System.currentTimeMillis(); }
    public List<Map<String,Object>> rows(String sql, Object... args) {
        return jdbc.query(sql, (rs,n) -> {
            Map<String,Object> row = new LinkedHashMap<>();
            var meta = rs.getMetaData();
            for (int i=1;i<=meta.getColumnCount();i++) {
                String name = meta.getColumnLabel(i).toLowerCase(Locale.ROOT);
                StringBuilder key = new StringBuilder(); boolean upper = false;
                for(char c:name.toCharArray()) { if(c=='_') upper=true; else { key.append(upper?Character.toUpperCase(c):c);upper=false; } }
                Object value=rs.getObject(i);
                if(value instanceof java.sql.Clob clob) value=clob.getSubString(1,(int)clob.length());
                row.put(key.toString(),value);
            }
            return row;
        }, args);
    }
    public Map<String,Object> one(String sql, Object... args) { var rows=rows(sql,args); return rows.isEmpty()?null:rows.get(0); }
    public Map<String,Object> require(String sql,Object... args) { var row=one(sql,args); if(row==null) throw new Problem(404,"记录不存在或无权访问"); return row; }
    public int update(String sql,Object... args) { return jdbc.update(sql,args); }
    public long count(String sql,Object... args) { return Objects.requireNonNull(jdbc.queryForObject(sql,Long.class,args)); }
    public <T> T tx(Supplier<T> action) { return transaction.execute(status->action.get()); }
    public void tx(Runnable action) { tx(()->{action.run();return null;}); }
    public String json(Object value) { return json.writeValueAsString(value); }
    @SuppressWarnings("unchecked") public Map<String,Object> object(String value) { return json.readValue(value,Map.class); }
    @SuppressWarnings("unchecked") public List<String> strings(String value) { return json.readValue(value,List.class); }
    public Map<String,Object> page(String sql,String countSql,List<Object> args,int page,int size) {
        page=Math.max(1,page);size=Math.max(1,Math.min(200,size));
        long total=count(countSql,args.toArray());var params=new ArrayList<>(args);params.add(size);params.add((long)(page-1)*size);
        return Map.of("items",rows(sql+" LIMIT ? OFFSET ?",params.toArray()),"total",total,"page",page,"pageSize",size);
    }
    public void audit(String actor,String action,String target) {
        update("INSERT INTO qd_audit(id,actor_id,action_code,target_id,created_at) VALUES(?,?,?,?,?)",id(),actor,action,target,now());
    }
    public static String str(Map<String,?> row,String key) { Object value=row.get(key); return value==null?"":value.toString(); }
    public static long num(Map<String,?> row,String key) { Object value=row.get(key);return value==null?0:Long.parseLong(value.toString()); }
    public static boolean bool(Map<String,?> row,String key) { Object value=row.get(key);return Boolean.TRUE.equals(value)||"1".equals(String.valueOf(value)); }
}
