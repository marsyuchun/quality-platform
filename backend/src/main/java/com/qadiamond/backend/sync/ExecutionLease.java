package com.qadiamond.backend.sync;

import com.qadiamond.backend.core.*;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Component;
import java.util.function.Supplier;
import static com.qadiamond.backend.core.Db.*;

@Component
public class ExecutionLease {
    private final Db db;
    private static final long TTL=300_000;
    public ExecutionLease(Db db) {this.db=db;}
    public String acquire(String name) {
        String owner=id();long time=now();
        if(db.update("UPDATE qd_execution_lock SET owner_id=?,expires_at=? WHERE lock_name=? AND expires_at<?",owner,time+TTL,name,time)>0) return owner;
        try {db.update("INSERT INTO qd_execution_lock VALUES(?,?,?)",name,owner,time+TTL);return owner;} catch(DuplicateKeyException e) {return null;}
    }
    public <T> T guard(String name,String owner,Supplier<T> action) {
        return db.tx(()->{
            var row=db.require("SELECT * FROM qd_execution_lock WHERE lock_name=? FOR UPDATE",name);
            if(!owner.equals(str(row,"ownerId"))||num(row,"expiresAt")<now()) throw new Problem(409,"执行租约已失效，本次同步停止，进度未提交");
            db.update("UPDATE qd_execution_lock SET expires_at=? WHERE lock_name=? AND owner_id=?",now()+TTL,name,owner);
            return action.get();
        });
    }
    public void release(String name,String owner) {db.update("UPDATE qd_execution_lock SET expires_at=0 WHERE lock_name=? AND owner_id=?",name,owner);}
}
