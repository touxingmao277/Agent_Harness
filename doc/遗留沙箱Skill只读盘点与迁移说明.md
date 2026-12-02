# 遗留沙箱 Skill 只读盘点与迁移说明

## 目的与边界

本说明用于审阅长期运行的 `erp-sandbox` 中遗留 Skill 文件。此前在容器 `/skills/@zcwl/multi-search-engine/SKILL.md` 观察到旧 Skill 目录，而当前 `erp_agent` 数据库没有对应 `skill_registry` 激活记录。磁盘存在不等于已授权或可执行。

本修复不会自动删除、移动或覆盖容器文件，不会重建/停止 `erp-sandbox`，也不会修改 MongoDB 注册表或历史会话。以下命令均为用户审阅后手动执行的操作范例。

## 1. 只读盘点

先确认容器身份和挂载来源：

```powershell
docker inspect erp-sandbox --format '{{.Id}} {{.State.Status}} {{json .Mounts}}'
```

列出目标目录的文件、字节数和修改时间，不读取其他目录：

```powershell
docker exec erp-sandbox sh -lc 'find /skills/@zcwl/multi-search-engine -type f -printf "%p\t%s bytes\t%TY-%Tm-%TdT%TH:%TM:%TS\n"'
```

计算目标目录内文件的 SHA-256 摘要：

```powershell
docker exec erp-sandbox sh -lc 'find /skills/@zcwl/multi-search-engine -type f -exec sha256sum {} \;'
```

查看目录占用和文件数量：

```powershell
docker exec erp-sandbox sh -lc 'du -sh /skills/@zcwl/multi-search-engine; find /skills/@zcwl/multi-search-engine -type f | wc -l'
```

盘点结果应由用户确认是否包含个人修改、凭据、依赖脚本或被其他进程引用的内容。不要将可能包含密钥的文件内容粘贴到对话或日志。

## 2. 备份与验证

如决定保留，先从精确目标路径复制到宿主机新建的隔离目录。以下示例使用 Docker 导出归档；目标目录必须由操作者先确认为空且有足够空间：

```powershell
$backupDir = 'E:\CODE\Harness\ERP-AGENT-local-test-erp\data\legacy-skill-backup'
New-Item -ItemType Directory -Path $backupDir -Force
docker cp erp-sandbox:/skills/@zcwl/multi-search-engine "$backupDir\multi-search-engine"
```

导出后逐文件计算哈希，并与容器端清单核对：

```powershell
Get-ChildItem -LiteralPath "$backupDir\multi-search-engine" -File -Recurse | Get-FileHash -Algorithm SHA256
```

在继续隔离前确认文件数量及哈希一致。若复制失败、数量不匹配或校验值不同，停止后续操作并保留容器原目录。

## 3. 可恢复隔离

只有在备份已校验、确认没有依赖方且用户明确决定隔离后，才考虑将该 Skill 包移动到同一容器内的明确隔离目录。移动前再次确认两个精确路径及目标是否已存在：

```powershell
docker exec erp-sandbox sh -lc 'test -d /skills/@zcwl/multi-search-engine && test ! -e /skills-quarantine/multi-search-engine-legacy'
```

完成确认后，操作者可手动执行：

```powershell
docker exec erp-sandbox sh -lc 'mkdir -p /skills-quarantine && mv /skills/@zcwl/multi-search-engine /skills-quarantine/multi-search-engine-legacy'
```

该步骤是用户决定后的隔离操作，不属于本修复自动行为。隔离后验证应用正常、容器仍运行、备份仍可读。不要对 `/skills`、容器根目录或通配路径执行递归删除。

## 4. 恢复

若隔离造成依赖故障，先确认原路径不存在且隔离路径存在，再移回原位：

```powershell
docker exec erp-sandbox sh -lc 'test ! -e /skills/@zcwl/multi-search-engine && test -d /skills-quarantine/multi-search-engine-legacy'
docker exec erp-sandbox sh -lc 'mkdir -p /skills/@zcwl && mv /skills-quarantine/multi-search-engine-legacy /skills/@zcwl/multi-search-engine'
```

若容器重建或原目录已不可恢复，可从已校验备份中恢复到经确认的容器路径；先检查目标目录状态，避免覆盖现存文件。恢复后再次核对 SHA-256 和应用行为。

## 5. 删除门槛

实际删除属于独立的破坏性操作，本说明不提供自动删除命令。只有在备份校验通过、依赖方确认、恢复演练可行，并且用户再次明确授权后，才应对 `/skills/@zcwl/multi-search-engine` 这一精确路径单独执行清理。任何路径不匹配或状态不确定时都应停止。
