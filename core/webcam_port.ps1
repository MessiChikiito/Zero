$ErrorActionPreference = 'Stop'

$id = $ExpectedCamera
if ($id -notmatch '^USB\\VID_32E6&PID_D412&MI_00\\[0-9A-Z&_-]+$') { exit 71 }
$deviceKey = 'HKLM:\SYSTEM\CurrentControlSet\Enum\' + $id
if ((Get-ItemProperty -LiteralPath $deviceKey -Name Service).Service -ne 'usbvideo') {
    exit 71
}

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;

public static class ZeroWebcamPort
{
    private const uint ReadConnectionInfo = 0x220448; // IOCTL_USB_GET_NODE_CONNECTION_INFORMATION_EX
    private const uint CyclePort = 0x220444;          // IOCTL_USB_HUB_CYCLE_PORT
    private const uint DeviceAddress = 0x1D;         // CM_DRP_ADDRESS

    [DllImport("cfgmgr32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern uint CM_Locate_DevNodeW(out uint node, string id, uint flags);

    [DllImport("cfgmgr32.dll")]
    private static extern uint CM_Get_DevNode_Status(out uint status, out uint problem, uint node, uint flags);

    [DllImport("cfgmgr32.dll")]
    private static extern uint CM_Get_Parent(out uint parent, uint node, uint flags);

    [DllImport("cfgmgr32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern uint CM_Get_Device_IDW(uint node, StringBuilder buffer, uint length, uint flags);

    [DllImport("cfgmgr32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern uint CM_Get_DevNode_Registry_PropertyW(uint node, uint property, out uint type,
        out uint value, ref uint length, uint flags);

    [DllImport("cfgmgr32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern uint CM_Get_Device_Interface_List_SizeW(out uint length, ref Guid type, string id, uint flags);

    [DllImport("cfgmgr32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern uint CM_Get_Device_Interface_ListW(ref Guid type, string id, IntPtr buffer, uint length, uint flags);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern SafeFileHandle CreateFile(string name, uint access, uint share, IntPtr security, uint creation, uint flags, IntPtr template);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool DeviceIoControl(SafeFileHandle handle, uint code, byte[] input, uint inputSize,
        [Out] byte[] output, uint outputSize, out uint returned, IntPtr overlapped);

    public static bool GetState(string id, out uint status, out uint problem)
    {
        uint node;
        status = 0;
        problem = 0;
        return CM_Locate_DevNodeW(out node, id, 0) == 0 &&
            CM_Get_DevNode_Status(out status, out problem, node, 0) == 0;
    }

    public static int CycleCameraPort(string id)
    {
        uint camera, parent, hub;
        if (CM_Locate_DevNodeW(out camera, id, 0) != 0 ||
            CM_Get_Parent(out parent, camera, 0) != 0 ||
            CM_Get_Parent(out hub, parent, 0) != 0) return 73;
        StringBuilder deviceId = new StringBuilder(256);
        if (CM_Get_Device_IDW(parent, deviceId, (uint)deviceId.Capacity, 0) != 0 ||
            !deviceId.ToString().StartsWith(@"USB\VID_32E6&PID_D412\", StringComparison.OrdinalIgnoreCase)) return 73;
        uint port, kind, size = 4;
        if (CM_Get_DevNode_Registry_PropertyW(parent, DeviceAddress, out kind, out port, ref size, 0) != 0 ||
            kind != 4 || size != 4 || port == 0 || port > 255) return 74;
        deviceId.Clear();
        if (CM_Get_Device_IDW(hub, deviceId, (uint)deviceId.Capacity, 0) != 0) return 73;
        return Cycle(deviceId.ToString(), port);
    }

    private static int Cycle(string hubId, uint port)
    {
        Guid type = new Guid("f18a0e88-c30c-11d0-8815-00a0c906bed8");
        uint length;
        uint result = CM_Get_Device_Interface_List_SizeW(out length, ref type, hubId, 0);
        if (result != 0) return 10000 + (int)result;
        if (length < 3 || length > 4096) return 75;
        IntPtr buffer = Marshal.AllocHGlobal((int)length * 2);
        string path;
        try
        {
            result = CM_Get_Device_Interface_ListW(ref type, hubId, buffer, length, 0);
            if (result != 0) return 10000 + (int)result;
            path = Marshal.PtrToStringUni(buffer);
            if (String.IsNullOrEmpty(path) || path.Length + 1 >= length ||
                Marshal.ReadInt16(buffer, (path.Length + 1) * 2) != 0) return 75;
        }
        finally { Marshal.FreeHGlobal(buffer); }

        using (SafeFileHandle handle = CreateFile(path, 0x40000000, 3, IntPtr.Zero, 3, 0, IntPtr.Zero))
        {
            if (handle.IsInvalid) return 20000 + Marshal.GetLastWin32Error();
            uint returned;
            byte[] descriptor = new byte[512];
            Buffer.BlockCopy(BitConverter.GetBytes(port), 0, descriptor, 0, 4);
            if (!DeviceIoControl(handle, ReadConnectionInfo, descriptor, (uint)descriptor.Length,
                descriptor, (uint)descriptor.Length, out returned, IntPtr.Zero)) return 30000 + Marshal.GetLastWin32Error();
            if (returned < 16 || BitConverter.ToUInt16(descriptor, 12) != 0x32e6 ||
                BitConverter.ToUInt16(descriptor, 14) != 0xd412) return 76;
            byte[] request = new byte[8];
            Buffer.BlockCopy(BitConverter.GetBytes(port), 0, request, 0, 4);
            if (!DeviceIoControl(handle, CyclePort, request, 8, request, 8, out returned, IntPtr.Zero))
                return 40000 + Marshal.GetLastWin32Error();
            return 0;
        }
    }
}
'@

function Get-CameraState {
    [uint32]$status = 0
    [uint32]$problem = 0
    if ([ZeroWebcamPort]::GetState($id, [ref]$status, [ref]$problem)) {
        @{ Problem = $problem; Pending = ($status -band 0x100) -ne 0 }
    }
}

function Wait-CameraState {
    for ($attempt = 0; $attempt -lt 50; $attempt++) {
        $state = Get-CameraState
        if ($null -ne $state -and -not $state.Pending) { return $state }
        Start-Sleep -Milliseconds 100
    }
    return $null
}

$state = Get-CameraState
if ($null -eq $state) { exit 70 }
if ($state.Pending) {
    $code = [ZeroWebcamPort]::CycleCameraPort($id)
    if ($code -ne 0) { exit $code }
    $state = Wait-CameraState
    if ($null -eq $state) { exit 3010 }
}

$expectedProblem = if ($EnableCamera) { 0 } else { 22 }
if ($state.Problem -eq $expectedProblem) { exit 0 }
$action = if ($EnableCamera) { '/enable-device' } else { '/disable-device' }
& "$env:SystemRoot\System32\pnputil.exe" $action $id | Out-Null
$code = $LASTEXITCODE
if ($code -notin 50, 3010) { exit $code }

$state = Get-CameraState
if ($null -eq $state -or -not $state.Pending) { exit $code }
$flags = (Get-ItemProperty -LiteralPath $deviceKey -Name ConfigFlags).ConfigFlags
$disableScheduled = ($flags -band 1) -ne 0
# Reinicia el puerto solo si Windows guardó el cambio solicitado.
if ($disableScheduled -eq $EnableCamera) { exit $code }
$restartCode = [ZeroWebcamPort]::CycleCameraPort($id)
if ($restartCode -ne 0) { exit $restartCode }
$state = Wait-CameraState
if ($null -ne $state -and $state.Problem -eq $expectedProblem) { exit 0 }
exit 3010
