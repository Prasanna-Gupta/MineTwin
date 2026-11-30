// MinePlayerController.h — selection + operator commands. Every command goes to the backend;
// the screen only changes when the NEXT telemetry frame says the simulation changed.
#pragma once

#include "CoreMinimal.h"
#include "GameFramework/PlayerController.h"
#include "MinePlayerController.generated.h"

class AMineEntity;
class AMineWorld;
class USimLinkSubsystem;
class UUserWidget;

UCLASS()
class MINETWIN_API AMinePlayerController : public APlayerController
{
	GENERATED_BODY()

public:
	AMinePlayerController();

	// Optional UMG panel (Day 6). Set it in a BP child of this controller.
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|UI") TSubclassOf<UUserWidget> HUDWidgetClass;

	// ── selection ───────────────────────────────────────────────────────────
	UFUNCTION(BlueprintCallable, Category = "Mine") void Select(AMineEntity* Entity);
	UFUNCTION(BlueprintPure, Category = "Mine") AMineEntity* GetSelected() const { return Selected.Get(); }
	UFUNCTION(BlueprintPure, Category = "Mine") int32 GetSelectedTruckId() const;        // -1 if none
	UFUNCTION(BlueprintPure, Category = "Mine") FString GetSelectedTowerId() const;      // "" if none

	// ── commands (bind UMG buttons straight to these) ───────────────────────
	UFUNCTION(BlueprintCallable, Category = "Mine|Commands") void Cmd_ToggleHoldSelected();
	UFUNCTION(BlueprintCallable, Category = "Mine|Commands") void Cmd_SendSelectedTruckTo(const FString& NodeId);
	UFUNCTION(BlueprintCallable, Category = "Mine|Commands") void Cmd_ToggleSelectedTower();
	UFUNCTION(BlueprintCallable, Category = "Mine|Commands") void Cmd_GoToCursor();
	UFUNCTION(BlueprintCallable, Category = "Mine|Commands") void Cmd_TogglePause();
	UFUNCTION(BlueprintCallable, Category = "Mine|Commands") void Cmd_SetSimSpeed(float Speed);
	UFUNCTION(BlueprintCallable, Category = "Mine|Commands") void Cmd_FasterSim();
	UFUNCTION(BlueprintCallable, Category = "Mine|Commands") void Cmd_SlowerSim();
	// Tower batteries: B recharges the selected tower (or all towers if none is selected),
	// V cycles how fast batteries drain (sim default x18 -> x6 -> x1 real time).
	UFUNCTION(BlueprintCallable, Category = "Mine|Commands") void Cmd_RechargeTowers();
	UFUNCTION(BlueprintCallable, Category = "Mine|Commands") void Cmd_CycleBatteryDrain();

	// ── text for HUD / UMG ──────────────────────────────────────────────────
	UFUNCTION(BlueprintPure, Category = "Mine|UI") FString GetStatusText() const;
	UFUNCTION(BlueprintPure, Category = "Mine|UI") FString GetSelectionText() const;
	UFUNCTION(BlueprintPure, Category = "Mine|UI") FString GetHelpText() const;

	// Dashboard buttons / rows call this (see AMineHUD::HandleClick).
	void UiAction(FName Action, const FString& Arg);
	float GetDrainRate() const;

	USimLinkSubsystem* GetLink() const;
	AMineWorld* GetMineWorld() const;

protected:
	virtual void BeginPlay() override;
	virtual void SetupInputComponent() override;

private:
	void OnLeftClick();
	void OnFollow();
	void OnClearSelection();
	void OnZoomIn();
	void OnZoomOut();
	void OnToggleLinks();
	void OnToggleRadius();
	void OnFrameMine();
	void OnBiggerEntities();
	void OnSmallerEntities();
	void SelectTruckIndex(int32 Index);
	void Sel1() { SelectTruckIndex(0); } void Sel2() { SelectTruckIndex(1); } void Sel3() { SelectTruckIndex(2); }
	void Sel4() { SelectTruckIndex(3); } void Sel5() { SelectTruckIndex(4); } void Sel6() { SelectTruckIndex(5); }
	void Sel7() { SelectTruckIndex(6); } void Sel8() { SelectTruckIndex(7); } void Sel9() { SelectTruckIndex(8); }
	void OnCycleTower();
	void OnToggleDashboard();
	void OnToggleMiniMap();

	TWeakObjectPtr<AMineEntity> Selected;
	int32 TowerCycleIndex = 0;
	int32 DrainIndex = 0;
};
