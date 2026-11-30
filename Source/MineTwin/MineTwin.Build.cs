// Replace the generated MineTwin.Build.cs with this file.
// Do NOT touch MineTwin.cpp / MineTwin.h (the module files the template created).
using UnrealBuildTool;

public class MineTwin : ModuleRules
{
	public MineTwin(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;

		PublicDependencyModuleNames.AddRange(new string[]
		{
			"Core", "CoreUObject", "Engine", "InputCore", "EnhancedInput",
			"UMG", "Slate", "SlateCore",
			"WebSockets", "Json", "JsonUtilities",
			"ProceduralMeshComponent"
		});
	}
}
