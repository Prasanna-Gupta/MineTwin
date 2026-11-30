// MineHUD.h — operator dashboard drawn on the Canvas (no UMG assets needed):
// KPI cards, fleet table, tower table, event log, mini-map, selection panel, key help.
#pragma once

#include "CoreMinimal.h"
#include "GameFramework/HUD.h"
#include "MineHUD.generated.h"

class USimLinkSubsystem;
class UFont;

UCLASS()
class MINETWIN_API AMineHUD : public AHUD
{
	GENERATED_BODY()
public:
	virtual void DrawHUD() override;

	UPROPERTY(EditAnywhere, Category = "HUD") float TextScale = 1.2f;
	UPROPERTY(EditAnywhere, Category = "HUD") bool bDrawPanels = true;
	UPROPERTY(EditAnywhere, Category = "HUD") bool bShowDashboard = true;   // U
	UPROPERTY(EditAnywhere, Category = "HUD") bool bShowMiniMap = true;     // M
	UPROPERTY(EditAnywhere, Category = "HUD") float MiniMapSize = 320.f;

	// Called by the controller on left click; true = the click hit a button/row/map and was handled.
	bool HandleClick(const FVector2D& Mouse);

	void ToggleDashboard() { bShowDashboard = !bShowDashboard; }
	void ToggleMiniMap() { bShowMiniMap = !bShowMiniMap; }

	// KPIs counted in Unreal from telemetry transitions (loaded <-> empty).
	int32 GetLoads() const { return Loads; }
	int32 GetDumps() const { return Dumps; }
	float GetTonnesMoved() const { return TonnesMoved; }

private:
	float DrawPanel(const FString& Text, float X, float Y, bool bAlignRight, const FLinearColor& Color);   // returns bottom Y

	// Clickable regions, rebuilt every frame.
	struct FUiHit { FVector2f Min; FVector2f Max; FName Action; FString Arg; };
	TArray<FUiHit> Hits;
	FVector2f MouseNow = FVector2f(-1.f, -1.f);
	bool IsHover(float X, float Y, float W, float H) const;
	void AddHit(float X, float Y, float W, float H, FName Action, const FString& Arg = FString());
	float Button(const FString& Label, float X, float Y, FName Action, const FLinearColor& Color, bool bActive = false, const FString& Arg = FString());
	void DrawControlBar(float CenterX, float Y);
	void DrawContextButtons(float RightX, float Y);

	// Mini-map transform (sim metres <-> screen), kept for click-to-jump.
	bool bMapValid = false;
	float MapOffX = 0.f, MapOffY = 0.f, MapPxPerM = 1.f, MapMinY = 0.f, MapMaxX = 0.f;
	void UpdateKpis(const USimLinkSubsystem* Link);
	float DrawKpiCards(const USimLinkSubsystem* Link, float Left, float Y);
	float DrawFleet(const USimLinkSubsystem* Link, float X, float Y);
	float DrawTowers(const USimLinkSubsystem* Link, float X, float Y);
	void DrawMiniMap(const USimLinkSubsystem* Link, float X, float Y, float Size);
	void Txt(const FString& S, float X, float Y, const FLinearColor& C, float Scale = 1.f);
	float TxtW(const FString& S, float Scale = 1.f);

	// KPI state
	int32 LastFrame = -1;
	int32 Loads = 0;
	int32 Dumps = 0;
	float TonnesMoved = 0.f;
	float FirstSimTime = -1.f;
	float CycleSum = 0.f;
	int32 CycleCount = 0;
	TMap<int32, bool> WasLoaded;
	TMap<int32, float> LastPayload;
	TMap<int32, float> LastLoadTime;
};
