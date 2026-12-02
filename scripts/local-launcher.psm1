function Stop-StartedProcessTree {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][int]$Pid
    )

    if (-not (Get-Process -Id $Pid -ErrorAction SilentlyContinue)) {
        return
    }

    # A process may exit between the lookup and taskkill. Cleanup must never
    # replace the startup exception that triggered it.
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
