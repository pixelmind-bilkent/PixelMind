using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;

namespace PixelMind.Bridge.Editor
{
    /// <summary>Desktop test builds for PixelMind. Menu: PixelMind/Build macOS test build, or from a terminal:
    /// Unity -batchmode -quit -projectPath . -executeMethod PixelMind.Bridge.Editor.PixelMindBuild.MacOS</summary>
    public static class PixelMindBuild
    {
        [MenuItem("PixelMind/Build macOS test build")]
        public static void MacOS()
        {
            var scenes = EditorBuildSettings.scenes.Where(s => s.enabled).Select(s => s.path).ToArray();
            var output = Path.Combine("Builds", PlayerSettings.productName.Replace(" ", "") + ".app");
            PlayerSettings.fullScreenMode = FullScreenMode.Windowed;
            PlayerSettings.defaultScreenWidth = 540;
            PlayerSettings.defaultScreenHeight = 960;
            PlayerSettings.resizableWindow = false;
            PlayerSettings.runInBackground = true;
            // Mono is always installed with the editor; IL2CPP needs an extra module and is not needed for tests.
            PlayerSettings.SetScriptingBackend(UnityEditor.Build.NamedBuildTarget.Standalone, ScriptingImplementation.Mono2x);
            var report = BuildPipeline.BuildPlayer(new BuildPlayerOptions
            {
                scenes = scenes,
                locationPathName = output,
                target = BuildTarget.StandaloneOSX,
                options = BuildOptions.Development,
            });
            Debug.Log("PixelMind build: " + report.summary.result + " -> " + output);
            if (Application.isBatchMode && report.summary.result != UnityEditor.Build.Reporting.BuildResult.Succeeded)
                EditorApplication.Exit(1);
        }
    }
}
