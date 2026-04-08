# 签名算法说明

## 签名规则

### 1. 请求签名

```java
// 签名字段
timestamp: 当前时间戳 (毫秒)
sign: MD5(body + appSecret + timestamp).toLowerCase()
```

### 2. 签名步骤

```java
// Step 1: 构建请求体
String body = JSON.toJSONString(requestData);

// Step 2: 获取当前时间戳
long timestamp = System.currentTimeMillis();

// Step 3: 拼接待签名字符串
String signStr = body + appSecret + timestamp;

// Step 4: 计算 MD5
String sign = MD5.create().digestHex(signStr).toLowerCase();

// Step 5: 将 timestamp 和 sign 加入请求体
requestData.put("timestamp", timestamp);
requestData.put("sign", sign);
```

### 3. Java 示例

```java
import cn.hutool.crypto.digest.MD5;
import com.alibaba.fastjson2.JSON;

public class SignUtil {
    
    private static final String APP_SECRET = "your_app_secret";
    
    public static Map<String, Object> sign(Map<String, Object> params) {
        // 移除已有的签名字段
        params.remove("timestamp");
        params.remove("sign");
        
        // 序列化为 JSON
        String body = JSON.toJSONString(params);
        
        // 生成时间戳
        long timestamp = System.currentTimeMillis();
        
        // 计算签名
        String signStr = body + APP_SECRET + timestamp;
        String sign = MD5.create().digestHex(signStr).toLowerCase();
        
        // 添加签名字段
        params.put("timestamp", timestamp);
        params.put("sign", sign);
        
        return params;
    }
}
```

### 4. Python 示例

```python
import hashlib
import json
import time

APP_SECRET = "your_app_secret"

def sign(params):
    # 移除已有的签名字段
    params.pop("timestamp", None)
    params.pop("sign", None)
    
    # 序列化为 JSON
    body = json.dumps(params, separators=(',', ':'))
    
    # 生成时间戳
    timestamp = int(time.time() * 1000)
    
    # 计算签名
    sign_str = body + APP_SECRET + str(timestamp)
    sign_value = hashlib.md5(sign_str.encode()).hexdigest().lower()
    
    # 添加签名字段
    params["timestamp"] = timestamp
    params["sign"] = sign_value
    
    return params
```

## 签名验证

### 服务端验证流程

```java
// SignRequestBodyAdvice.java
public boolean verifySign(String body, long timestamp, String sign) {
    // 1. 验证时间戳有效性 (5分钟内)
    long now = System.currentTimeMillis();
    if (Math.abs(now - timestamp) > 5 * 60 * 1000) {
        return false;  // 时间戳过期
    }
    
    // 2. 重新计算签名
    String signStr = body + appSecret + timestamp;
    String expectedSign = MD5.create().digestHex(signStr).toLowerCase();
    
    // 3. 比较签名
    return expectedSign.equals(sign);
}
```

## 注意事项

1. **JSON 序列化一致性**
   - 确保 JSON 字段顺序一致
   - 不要有多余的空格
   - 使用 `separators=(',', ':')` (Python)

2. **时间戳**
   - 使用毫秒级时间戳
   - 服务端允许 5 分钟误差

3. **字符编码**
   - 统一使用 UTF-8 编码

4. **签名字段**
   - `timestamp` 和 `sign` 放在请求体内
   - 计算签名时不包含这两个字段

## 常见问题

### 签名错误排查

```
1. 检查 appSecret 是否正确
2. 检查 timestamp 是否为毫秒级
3. 检查 JSON 序列化是否一致
4. 检查 MD5 是否小写
5. 打印签名前的字符串对比
```

### 时间戳过期

```
1. 检查服务器时间是否同步
2. 检查本地时间是否正确
3. 使用 NTP 同步时间
```
