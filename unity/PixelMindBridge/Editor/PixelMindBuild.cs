using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;

namespace PixelMind.Bridge.Editor
{
    /// <summary>Desktop test builds for PixelMind. Menu: PixelMind/Build ... test build, or from a terminal:
    /// Unity -batchmode -quit -projectPath . -executeMethod PixelMind.Bridge.Editor.PixelMindBuild.MacOS
    /// (or .Windows, .Linux). Windows and Linux need that build support module in the Unity Hub.</summary>
    public static class PixelMindBuild
    {
        [MenuItem("PixelMind/Build macOS test build")]
        public static void MacOS() => Build(BuildTarget.StandaloneOSX, ".app");

        [MenuItem("PixelMind/Build Windows test build")]
        public static void Windows() => Build(BuildTarget.StandaloneWindows64, ".exe");

        [MenuItem("PixelMind/Build Linux test build")]
        public static void Linux() => Build(BuildTarget.StandaloneLinux64, ".x86_64");

        static void Build(BuildTarget target, string extension)
        {
            var scenes = EditorBuildSettings.scenes.Where(s => s.enabled).Select(s => s.path).ToArray();
            var output = Path.Combine("Builds", PlayerSettings.productName.Replace(" ", "") + extension);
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
                target = target,
                options = BuildOptions.Development,
            });
            Debug.Log("PixelMind build: " + report.summary.result + " -> " + output);
            if (Application.isBatchMode && report.summary.result != UnityEditor.Build.Reporting.BuildResult.Succeeded)
                EditorApplication.Exit(1);
        }
    }
}
