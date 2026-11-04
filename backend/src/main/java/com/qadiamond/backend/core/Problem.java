package com.qadiamond.backend.core;

public class Problem extends RuntimeException {
    public final int status;
    public final String code;
    public Problem(int status,String message) { this(status,"REQUEST_FAILED",message); }
    public Problem(int status,String code,String message) { super(message);this.status=status;this.code=code; }
}
