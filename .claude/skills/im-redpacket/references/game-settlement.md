# 红包游戏结算逻辑

## 游戏类型

### 雷红包

发红包时设置雷号 (0-9)，抢到的金额尾数等于雷号即为中雷。

**规则**:
- 中雷者需要赔付给发包者
- 赔付金额 = 抢到金额 × 倍数
- 倍数由群主设置

## 结算流程详解

### 1. 触发结算

```java
// JoinGameBiz.java
// 当红包被抢完时触发
if (remainCount <= 0) {
    gameFinishedSettlement.settle(templateId);
}
```

### 2. 结算主流程

```java
// GameFinishedSettlement.settle()
public void settle(String templateId) {
    // 1. 加锁防止重复结算
    RLock lock = redissonClient.getLock(lockKey);
    
    // 2. 获取游戏信息
    Game game = gameService.getByTemplateId(templateId);
    
    // 3. 获取所有参与者冻结记录
    List<GameFreeze> freezeList = gameFreezeService.listByGameId(gameId);
    
    // 4. 计算中雷者
    List<GameFreeze> thunderList = freezeList.stream()
        .filter(f -> isThunder(f.getGrabAmount(), game.getThunderNumber()))
        .collect(toList());
    
    // 5. 计算赔付
    for (GameFreeze thunder : thunderList) {
        BigDecimal payAmount = calculatePayAmount(thunder, game);
        // 从中雷者转账给发包者
        transferToIssuer(thunder, payAmount);
    }
    
    // 6. 解冻所有参与者
    for (GameFreeze freeze : freezeList) {
        unfreezeBalance(freeze);
    }
    
    // 7. 更新游戏状态
    game.setStatus(FINISHED);
    gameService.updateById(game);
    
    // 8. 推送结算结果
    gamePublisher.publishSettlement(game, freezeList);
}
```

### 3. 中雷判断

```java
private boolean isThunder(BigDecimal amount, int thunderNumber) {
    // 取金额的个位数
    int lastDigit = amount.multiply(new BigDecimal(100))
        .remainder(new BigDecimal(10))
        .intValue();
    return lastDigit == thunderNumber;
}
```

### 4. 赔付计算

```java
private BigDecimal calculatePayAmount(GameFreeze thunder, Game game) {
    // 赔付金额 = 抢到金额 × 赔付倍数
    BigDecimal grabAmount = thunder.getGrabAmount();
    BigDecimal multiple = game.getPayMultiple();
    BigDecimal payAmount = grabAmount.multiply(multiple);
    
    // 检查是否超过冻结金额
    if (payAmount.compareTo(thunder.getAmount()) > 0) {
        payAmount = thunder.getAmount(); // 最多赔付冻结金额
    }
    
    return payAmount;
}
```

### 5. 资金转账

```java
private void transferToIssuer(GameFreeze thunder, BigDecimal payAmount) {
    // 调用 ZHOTC 冻结转账
    FrozenTransferAmountReq req = new FrozenTransferAmountReq();
    req.setMemberId(thunder.getOtcMemberId());      // 中雷者
    req.setToMemberId(game.getIssuerOtcMemberId()); // 发包者
    req.setAmount(payAmount);
    req.setFlowNo(thunder.getFlowNo());  // 使用冻结流水号
    req.setCoinName(game.getCoinName());
    
    zhOtcAdminWalletApi.frozenTransferAmount(req);
}
```

### 6. 解冻余额

```java
private void unfreezeBalance(GameFreeze freeze) {
    // 计算剩余解冻金额
    BigDecimal unfreezeAmount = freeze.getAmount().subtract(freeze.getPaidAmount());
    
    if (unfreezeAmount.compareTo(BigDecimal.ZERO) > 0) {
        UnfrozenBalanceReq req = new UnfrozenBalanceReq();
        req.setMemberId(freeze.getOtcMemberId());
        req.setAmount(unfreezeAmount);
        req.setFlowNo(freeze.getFlowNo());
        
        zhOtcAdminWalletApi.unfrozenBalance(req);
    }
}
```

## 异常处理

### 补偿机制

```java
// FinishedSettlementCompensate.java
// 结算失败时的补偿任务
public void compensate(String templateId, int retryCount) {
    if (retryCount > MAX_RETRY) {
        // 记录错误日志，人工介入
        return;
    }
    
    try {
        settle(templateId);
    } catch (Exception e) {
        // 延迟重试
        gamePublisher.publishRetry(templateId, retryCount + 1);
    }
}
```

### 回滚处理

```java
// RollbackRedPacketCompensate.java
// 红包发送失败时的回滚
public void rollback(String templateId) {
    // 1. 解冻发送者余额
    // 2. 删除 template 记录
    // 3. 撤回消息
}
```

## 手续费处理

```java
// 游戏结束时扣除手续费
BigDecimal feeRate = feeRateService.getGameFeeRate();
BigDecimal totalAmount = game.getTotalAmount();
BigDecimal fee = totalAmount.multiply(feeRate);

// 从发包者扣除手续费
AdjustMemberAmountReq req = new AdjustMemberAmountReq();
req.setMemberId(game.getIssuerOtcMemberId());
req.setAmount(fee);
req.setIsUp(false);  // 扣款
req.setOperateType(AdjustWalletOperateEnum.GAME_FEE);

zhOtcAdminWalletApi.adjustMemberAmount(req);
```
