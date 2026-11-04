package com.qadiamond.backend.auth;

import java.io.Serializable;
import java.security.Principal;

public record Identity(String id,String username,long version) implements Principal,Serializable {
    @Override public String getName() { return username; }
}
