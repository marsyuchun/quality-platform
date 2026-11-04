package com.qadiamond.backend.core;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;
import java.nio.file.*;
import java.nio.file.attribute.PosixFilePermissions;
import java.security.SecureRandom;
import java.util.Base64;
import java.nio.charset.StandardCharsets;

@Component
public class SecretVault {
    private final byte[] key;
    private final SecureRandom random=new SecureRandom();
    public SecretVault(@Value("${qa.encryption-key:}") String configured,@Value("${qa.runtime-dir}") String runtime) throws Exception {
        if(!configured.isBlank()) key=Base64.getDecoder().decode(configured);
        else {
            Path file=Path.of(runtime,"encryption.key");Files.createDirectories(file.getParent());
            if(!Files.exists(file)) {
                byte[] generated=new byte[32];random.nextBytes(generated);
                writePrivate(file,Base64.getEncoder().encodeToString(generated));
            }
            key=Base64.getDecoder().decode(Files.readString(file).trim());
        }
        if(key.length!=32) throw new IllegalStateException("QA_ENCRYPTION_KEY 必须是 Base64 编码的 32 字节密钥");
    }
    public static void writePrivate(Path file,String value) throws Exception {
        try { Files.createFile(file,PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rw-------"))); }
        catch(UnsupportedOperationException e) { Files.createFile(file); }
        Files.writeString(file,value,StandardOpenOption.WRITE);
    }
    public String encrypt(String plain) {
        try {
            byte[] iv=new byte[12];random.nextBytes(iv);var cipher=Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE,new SecretKeySpec(key,"AES"),new GCMParameterSpec(128,iv));
            return Base64.getEncoder().encodeToString(iv)+":"+Base64.getEncoder().encodeToString(cipher.doFinal(plain.getBytes(StandardCharsets.UTF_8)));
        } catch(Exception e) { throw new IllegalStateException("令牌加密失败"); }
    }
    public String decrypt(String value) {
        try {
            var parts=value.split(":");var cipher=Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE,new SecretKeySpec(key,"AES"),new GCMParameterSpec(128,Base64.getDecoder().decode(parts[0])));
            return new String(cipher.doFinal(Base64.getDecoder().decode(parts[1])),StandardCharsets.UTF_8);
        } catch(Exception e) { throw new Problem(503,"令牌解密失败，请恢复原加密密钥或重新配置令牌"); }
    }
}
