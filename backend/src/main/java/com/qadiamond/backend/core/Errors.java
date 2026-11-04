package com.qadiamond.backend.core;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.dao.DataIntegrityViolationException;
import java.util.Map;

@RestControllerAdvice
public class Errors {
    @ExceptionHandler(Problem.class) ResponseEntity<?> problem(Problem e) { return ResponseEntity.status(e.status).body(Map.of("code",e.code,"message",e.getMessage())); }
    @ExceptionHandler({MethodArgumentNotValidException.class,IllegalArgumentException.class,org.springframework.http.converter.HttpMessageNotReadableException.class})
    ResponseEntity<?> invalid(Exception e) { return ResponseEntity.badRequest().body(Map.of("code","INVALID_INPUT","message","输入内容无效，请检查必填项、长度及格式")); }
    @ExceptionHandler(DataIntegrityViolationException.class) ResponseEntity<?> conflict(Exception e) { return ResponseEntity.status(409).body(Map.of("code","CONFLICT","message","记录已存在，或当前状态不允许此操作")); }
    @ExceptionHandler(Exception.class) ResponseEntity<?> unexpected(Exception e) {
        // 仅记录异常类型，避免数据库连接和云效令牌通过异常信息泄漏。
        org.slf4j.LoggerFactory.getLogger(Errors.class).error("接口处理失败：{}", e.getClass().getName());
        return ResponseEntity.internalServerError().body(Map.of("code","INTERNAL_ERROR","message","操作失败，请检查服务日志或稍后重试"));
    }
}
