using System;
using System.IO;
using System.Diagnostics;
using System.Text;
using System.Collections.Generic;
using System.Windows.Forms;
using System.Web.Script.Serialization;
using System.Reflection;
[assembly: AssemblyTitle("证迹 ForensicTool")]
[assembly: AssemblyProduct("证迹 ForensicTool")]
[assembly: AssemblyCompany("ForensicTool")]
[assembly: AssemblyDescription("证迹取证工作台启动程序")]
[assembly: AssemblyVersion("2.17.1.0")]
[assembly: AssemblyFileVersion("2.17.1.0")]
internal static class Launcher {
  [STAThread]
  private static int Main(string[] args) {
    string userRoot=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ForensicTool");
    string data=Path.Combine(userRoot,"data");
    try {
      string config=Path.Combine(userRoot,"launcher.json");
      if(File.Exists(config)) {
        var value=new JavaScriptSerializer().Deserialize<Dictionary<string,string>>(File.ReadAllText(config,Encoding.UTF8));
        if(value.ContainsKey("data_directory")) data=Path.GetFullPath(value["data_directory"]);
      }
      bool check=false;string port="8765";
      for(int i=0;i<args.Length;i++) {
        if(args[i]=="--self-test")check=true;
        else if(args[i]=="--data-dir" && i+1<args.Length)data=Path.GetFullPath(args[++i]);
        else if(args[i]=="--port" && i+1<args.Length) {int n;if(!Int32.TryParse(args[++i],out n)||n<1024||n>65535)throw new Exception("本机端口无效");port=n.ToString();}
        else throw new Exception("无法识别启动参数："+args[i]);
      }
      string root=AppDomain.CurrentDomain.BaseDirectory;
      string python=Path.Combine(root,"runtime","pythonw.exe");
      string entry=Path.Combine(root,"app","desktop_launch.py");
      if(!File.Exists(python)||!File.Exists(entry))throw new Exception("程序文件不完整，请重新安装；不要单独移动启动EXE。");
      Directory.CreateDirectory(data);
      var start=new ProcessStartInfo(python,"-B \""+entry+"\""+(check?" --package-self-test":""));
      start.UseShellExecute=false;start.CreateNoWindow=true;
      start.WorkingDirectory=Path.Combine(root,"app");
      start.EnvironmentVariables["FORENSIC_DATA_DIR"]=data;
      start.EnvironmentVariables["FORENSIC_API_PORT"]=port;
      start.EnvironmentVariables["FORENSIC_INSTALLED"]=root;
      start.EnvironmentVariables["PYTHONIOENCODING"]="utf-8";
      start.EnvironmentVariables["PYTHONUTF8"]="1";
      start.EnvironmentVariables["HF_HUB_OFFLINE"]="1";
      start.EnvironmentVariables["PATH"]=Path.Combine(root,"app","vendor","git","mingw64","bin")+";"+Path.Combine(root,"app","vendor","git","usr","bin")+";"+start.EnvironmentVariables["PATH"];
      Process worker=Process.Start(start);
      if(check) {worker.WaitForExit();return worker.ExitCode;}
      return 0;
    } catch(Exception error) {
      Directory.CreateDirectory(userRoot);File.AppendAllText(Path.Combine(userRoot,"launcher-error.log"),DateTime.Now.ToString("s")+" "+error.ToString()+Environment.NewLine,Encoding.UTF8);
      MessageBox.Show("证迹启动失败："+error.Message+"\n日志："+Path.Combine(userRoot,"launcher-error.log"),"证迹启动提示",MessageBoxButtons.OK,MessageBoxIcon.Error);return 1;
    }
  }
}
