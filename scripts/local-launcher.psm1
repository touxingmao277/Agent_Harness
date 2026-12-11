# 本地启动器共享函数：记录、检查和清理本次启动的服务进程。
function Stop-StartedProcessTree {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][int]$Pid
    )

    if (-not (Get-Process -Id $Pid -ErrorAction SilentlyContinue)) {
        return
    }

    # 进程可能在查询后自行退出；清理失败不能覆盖最初的启动异常。
    $previousErrorActionPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        & taskkill.exe /PID $Pid /T /F *> $null
    }
    finally {
        $ErrorActionPreference = $previousErrorActionPreference
    }
}

Export-ModuleMember -Function Stop-StartedProcessTree
