using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
[assembly: AssemblyTitle("MediaKeepa")]
[assembly: AssemblyProduct("MediaKeepa Desktop")]
[assembly: AssemblyVersion("1.3.0.0")]
[assembly: AssemblyFileVersion("1.3.0.0")]

internal sealed class MainWindow : Form {
    private readonly string root = AppDomain.CurrentDomain.BaseDirectory;
    private readonly string data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "MediaKeepa Desktop");
    private readonly WebView2 browser = new WebView2();
    private readonly Label status = new Label();
    private readonly Process worker = new Process();
    private IntPtr job;
    private bool closing;
    private string origin, session;

    [STAThread]
    public static int Main(string[] args) {
        if (args.Length == 1 && args[0] == "--check-webview") {
            try { return String.IsNullOrEmpty(CoreWebView2Environment.GetAvailableBrowserVersionString()) ? 1 : 0; }
            catch { return 1; }
        }
        bool first;
        using (Mutex instance = new Mutex(true, @"Local\MediaKeepaDesktop.1", out first)) {
            if (!first) {
                foreach (Process other in Process.GetProcessesByName("MediaKeepa")) {
                    IntPtr window = other.MainWindowHandle;
                    if (window != IntPtr.Zero) {
                        if (IsIconic(window)) ShowWindow(window, 9);
                        SetForegroundWindow(window);
                        break;
                    }
                }
                return 0;
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new MainWindow());
        }
        return 0;
    }

    private MainWindow() {
        Text = "MediaKeepa";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        StartPosition = FormStartPosition.CenterScreen;
        MinimumSize = new Size(500, 430);
        Size bounds = Screen.PrimaryScreen.WorkingArea.Size;
        Size = new Size(Math.Min(1120, bounds.Width - 48), Math.Min(850, bounds.Height - 52));
        BackColor = Color.White;
        status.Text = "Starting MediaKeepa…";
        status.TextAlign = ContentAlignment.MiddleCenter;
        status.Font = new Font("Segoe UI", 14);
        status.ForeColor = Color.FromArgb(91, 63, 165);
        status.Dock = DockStyle.Fill;
        browser.Dock = DockStyle.Fill;
        Controls.Add(status);
        Controls.Add(browser);
        status.BringToFront();
        Shown += StartApp;
        FormClosing += delegate { closing = true; };
        FormClosed += delegate {
            browser.Dispose();
            if (job != IntPtr.Zero) CloseHandle(job);
            if (worker.StartInfo.FileName != "") {
                try { if (!worker.HasExited) worker.Kill(); } catch { }
            }
            worker.Dispose();
        };
    }

    private async void StartApp(object sender, EventArgs args) {
        try {
            Directory.CreateDirectory(data);
            worker.StartInfo = new ProcessStartInfo(Path.Combine(root, @"python\python.exe"), "-B -u desktop.py") {
                WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardOutput = true, RedirectStandardError = true
            };
            worker.EnableRaisingEvents = true;
            worker.Exited += delegate {
                if (!closing && IsHandleCreated)
                    BeginInvoke((Action)delegate { Fail("The local service closed. Please restart MediaKeepa."); });
            };
            worker.Start();
            AttachJob();
            worker.BeginErrorReadLine();
            Task<string> ready = worker.StandardOutput.ReadLineAsync();
            var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(data, "Profile"));
            if (closing) return;
            await browser.EnsureCoreWebView2Async(env);
            if (closing) return;
            if (await Task.WhenAny(ready, Task.Delay(45000)) != ready)
                throw new TimeoutException("The local service did not start in time.");
            string[] reply = ((await ready) ?? "").Split(' ');
            ushort port;
            if (reply.Length != 2 || !UInt16.TryParse(reply[0], out port) || reply[1].Length != 64)
                throw new InvalidOperationException("The local service could not start. Run MediaKeepa Setup to repair it.");
            origin = "http://127.0.0.1:" + port;
            session = reply[1];
            var page = browser.CoreWebView2;
            page.Settings.AreHostObjectsAllowed = false;
            page.Settings.IsWebMessageEnabled = false;
            page.Settings.AreDevToolsEnabled = false;
            page.Settings.IsStatusBarEnabled = false;
            page.Settings.IsZoomControlEnabled = true;
            page.AddWebResourceRequestedFilter(origin + "/*", CoreWebView2WebResourceContext.All);
            page.WebResourceRequested += delegate(object s, CoreWebView2WebResourceRequestedEventArgs e) {
                if (Local(e.Request.Uri))
                    e.Request.Headers.SetHeader("X-MediaKeepa-Session", session);
            };
            page.NavigationStarting += delegate(object s, CoreWebView2NavigationStartingEventArgs e) {
                if (Local(e.Uri)) return;
                e.Cancel = true;
                if (e.IsUserInitiated) External(e.Uri);
            };
            page.NewWindowRequested += delegate(object s, CoreWebView2NewWindowRequestedEventArgs e) {
                e.Handled = true;
                if (e.IsUserInitiated) External(e.Uri);
            };
            page.NavigationCompleted += delegate(object s, CoreWebView2NavigationCompletedEventArgs e) {
                if (closing || status.Visible == false) return;
                if (!e.IsSuccess || e.HttpStatusCode >= 400) {
                    Fail("Unable to load MediaKeepa on this PC. Please run Setup again.");
                    return;
                }
                status.Visible = false;
                browser.Focus();
            };
            page.Navigate(origin + "/downloader");
        } catch (Exception e) {
            Fail("MediaKeepa could not start.\n\n" + e.Message);
        }
    }

    private bool Local(string url) {
        return url.StartsWith(origin + "/", StringComparison.OrdinalIgnoreCase);
    }

    private void External(string url) {
        Uri dest;
        if (!Uri.TryCreate(url, UriKind.Absolute, out dest) || dest.Scheme != Uri.UriSchemeHttps) return;
        try { Process.Start(new ProcessStartInfo(dest.AbsoluteUri) { UseShellExecute = true }); }
        catch (Win32Exception) { MessageBox.Show(this, "Could not open your default browser.", "MediaKeepa"); }
    }

    private void Fail(string message) {
        if (closing) return;
        closing = true;
        MessageBox.Show(this, message, Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
        Close();
    }

    // A Windows job owns only our service and its descendants. Closing the app
    // also stops yt-dlp / FFmpeg if a transfer was still running.
    private void AttachJob() {
        job = CreateJobObject(IntPtr.Zero, null);
        if (job == IntPtr.Zero) throw new Win32Exception();
        ExtendedLimits limits = new ExtendedLimits();
        limits.Basic.Flags = 0x2000; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if (!SetInformationJobObject(job, 9, ref limits, (uint)Marshal.SizeOf(limits)) ||
            !AssignProcessToJobObject(job, worker.Handle)) throw new Win32Exception();
    }
    [StructLayout(LayoutKind.Sequential)] private struct BasicLimits {
        public long UserTime, JobTime;
        public uint Flags;
        public UIntPtr Min, Max;
        public uint Active;
        public UIntPtr Affinity;
        public uint Priority, Scheduling;
    }
    [StructLayout(LayoutKind.Sequential)] private struct ExtendedLimits {
        public BasicLimits Basic;
        public ulong ReadOps, WriteOps, OtherOps, ReadBytes, WriteBytes, OtherBytes;
        public UIntPtr ProcessLimit, JobLimit, ProcessPeak, JobPeak;
    }
    [DllImport("kernel32.dll", SetLastError=true)] private static extern IntPtr CreateJobObject(IntPtr attr, string name);
    [DllImport("kernel32.dll", SetLastError=true)] private static extern bool SetInformationJobObject(IntPtr job, int type, ref ExtendedLimits info, uint size);
    [DllImport("kernel32.dll", SetLastError=true)] private static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
    [DllImport("kernel32.dll")] private static extern bool CloseHandle(IntPtr handle);
    [DllImport("user32.dll")] private static extern bool ShowWindow(IntPtr hwnd, int cmd);
    [DllImport("user32.dll")] private static extern bool IsIconic(IntPtr hwnd);
    [DllImport("user32.dll")] private static extern bool SetForegroundWindow(IntPtr hwnd);
}
