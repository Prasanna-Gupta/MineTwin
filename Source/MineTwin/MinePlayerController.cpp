// MinePlayerController.cpp
#include "MinePlayerController.h"

#include "MineEntity.h"
#include "MineWorld.h"
#include "MineCameraPawn.h"
#include "MineHUD.h"
#include "SimLinkSubsystem.h"
#include "Blueprint/UserWidget.h"
#include "Components/InputComponent.h"
#include "Engine/GameInstance.h"
#include "EngineUtils.h"
#include "InputCoreTypes.h"

AMinePlayerController::AMinePlayerController()
{
	bShowMouseCursor = true;
	bEnableClickEvents = true;
	DefaultMouseCursor = EMouseCursor::Crosshairs;
}

void AMinePlayerController::BeginPlay()
{
	Super::BeginPlay();

	FInputModeGameAndUI Mode;
	Mode.SetHideCursorDuringCapture(false);
	Mode.SetLockMouseToViewportBehavior(EMouseLockMode::DoNotLock);
	SetInputMode(Mode);

	if (HUDWidgetClass)
	{
		if (UUserWidget* W = CreateWidget<UUserWidget>(this, HUDWidgetClass)) W->AddToViewport();
	}
}

void AMinePlayerController::SetupInputComponent()
{
	Super::SetupInputComponent();
	check(InputComponent);

	// Raw key bindings: no Input Action assets needed. (Esc is left alone — it stops Play-In-Editor.)
	InputComponent->BindKey(EKeys::LeftMouseButton, IE_Pressed, this, &AMinePlayerController::OnLeftClick);
	InputComponent->BindKey(EKeys::MouseScrollUp,   IE_Pressed, this, &AMinePlayerController::OnZoomIn);
	InputComponent->BindKey(EKeys::MouseScrollDown, IE_Pressed, this, &AMinePlayerController::OnZoomOut);
	InputComponent->BindKey(EKeys::F,         IE_Pressed, this, &AMinePlayerController::OnFollow);
	InputComponent->BindKey(EKeys::C,         IE_Pressed, this, &AMinePlayerController::OnClearSelection);
	InputComponent->BindKey(EKeys::H,         IE_Pressed, this, &AMinePlayerController::Cmd_ToggleHoldSelected);
	InputComponent->BindKey(EKeys::T,         IE_Pressed, this, &AMinePlayerController::Cmd_ToggleSelectedTower);
	InputComponent->BindKey(EKeys::G,         IE_Pressed, this, &AMinePlayerController::Cmd_GoToCursor);
	InputComponent->BindKey(EKeys::SpaceBar,  IE_Pressed, this, &AMinePlayerController::Cmd_TogglePause);
	InputComponent->BindKey(EKeys::Equals,    IE_Pressed, this, &AMinePlayerController::Cmd_FasterSim);
	InputComponent->BindKey(EKeys::Add,       IE_Pressed, this, &AMinePlayerController::Cmd_FasterSim);
	InputComponent->BindKey(EKeys::Hyphen,    IE_Pressed, this, &AMinePlayerController::Cmd_SlowerSim);
	InputComponent->BindKey(EKeys::Subtract,  IE_Pressed, this, &AMinePlayerController::Cmd_SlowerSim);
	InputComponent->BindKey(EKeys::L,         IE_Pressed, this, &AMinePlayerController::OnToggleLinks);
	InputComponent->BindKey(EKeys::R,         IE_Pressed, this, &AMinePlayerController::OnToggleRadius);
	InputComponent->BindKey(EKeys::Tab,       IE_Pressed, this, &AMinePlayerController::OnCycleTower);
	InputComponent->BindKey(EKeys::B,         IE_Pressed, this, &AMinePlayerController::Cmd_RechargeTowers);
	InputComponent->BindKey(EKeys::V,         IE_Pressed, this, &AMinePlayerController::Cmd_CycleBatteryDrain);
	InputComponent->BindKey(EKeys::U,         IE_Pressed, this, &AMinePlayerController::OnToggleDashboard);
	InputComponent->BindKey(EKeys::M,         IE_Pressed, this, &AMinePlayerController::OnToggleMiniMap);
	InputComponent->BindKey(EKeys::Home,      IE_Pressed, this, &AMinePlayerController::OnFrameMine);
	InputComponent->BindKey(EKeys::Zero,      IE_Pressed, this, &AMinePlayerController::OnFrameMine);
	InputComponent->BindKey(EKeys::RightBracket, IE_Pressed, this, &AMinePlayerController::OnBiggerEntities);
	InputComponent->BindKey(EKeys::LeftBracket,  IE_Pressed, this, &AMinePlayerController::OnSmallerEntities);
	InputComponent->BindKey(EKeys::One,   IE_Pressed, this, &AMinePlayerController::Sel1);
	InputComponent->BindKey(EKeys::Two,   IE_Pressed, this, &AMinePlayerController::Sel2);
	InputComponent->BindKey(EKeys::Three, IE_Pressed, this, &AMinePlayerController::Sel3);
	InputComponent->BindKey(EKeys::Four,  IE_Pressed, this, &AMinePlayerController::Sel4);
	InputComponent->BindKey(EKeys::Five,  IE_Pressed, this, &AMinePlayerController::Sel5);
	InputComponent->BindKey(EKeys::Six,   IE_Pressed, this, &AMinePlayerController::Sel6);
	InputComponent->BindKey(EKeys::Seven, IE_Pressed, this, &AMinePlayerController::Sel7);
	InputComponent->BindKey(EKeys::Eight, IE_Pressed, this, &AMinePlayerController::Sel8);
	InputComponent->BindKey(EKeys::Nine,  IE_Pressed, this, &AMinePlayerController::Sel9);
}

USimLinkSubsystem* AMinePlayerController::GetLink() const
{
	const UGameInstance* GI = GetGameInstance();
	return GI ? GI->GetSubsystem<USimLinkSubsystem>() : nullptr;
}

AMineWorld* AMinePlayerController::GetMineWorld() const
{
	TActorIterator<AMineWorld> It(GetWorld());
	return It ? *It : nullptr;
}

// ─────────────────────────────────────────────────────────────────────────────
//  Selection
// ─────────────────────────────────────────────────────────────────────────────
void AMinePlayerController::Select(AMineEntity* Entity)
{
	if (Selected.IsValid()) Selected->SetSelected(false);
	Selected = Entity;
	if (Entity) Entity->SetSelected(true);
}

void AMinePlayerController::OnLeftClick()
{
	// Dashboard first: a click on a button, table row or the mini-map never selects what is behind it.
	if (AMineHUD* Hud = Cast<AMineHUD>(GetHUD()))
	{
		float MX = 0.f, MY = 0.f;
		if (GetMousePosition(MX, MY) && Hud->HandleClick(FVector2D(MX, MY))) return;
	}

	FHitResult Hit;
	if (GetHitResultUnderCursor(ECC_Visibility, false, Hit))
	{
		if (AMineEntity* E = Cast<AMineEntity>(Hit.GetActor()))
		{
			Select(E);
			return;
		}
	}
	// Clicking empty ground keeps the selection (so G can be used); press C to clear.
}

void AMinePlayerController::OnClearSelection()
{
	Select(nullptr);
	if (AMineCameraPawn* CamPawn = Cast<AMineCameraPawn>(GetPawn())) CamPawn->StopFollowing();
}

void AMinePlayerController::OnFollow()
{
	if (AMineCameraPawn* CamPawn = Cast<AMineCameraPawn>(GetPawn()))
	{
		if (CamPawn->IsFollowing()) CamPawn->StopFollowing();
		else if (Selected.IsValid()) CamPawn->Follow(Selected.Get(), true);
	}
}

void AMinePlayerController::OnZoomIn()  { if (AMineCameraPawn* P = Cast<AMineCameraPawn>(GetPawn())) P->Zoom(1.f); }
void AMinePlayerController::OnZoomOut() { if (AMineCameraPawn* P = Cast<AMineCameraPawn>(GetPawn())) P->Zoom(-1.f); }
void AMinePlayerController::OnToggleLinks()  { if (AMineWorld* W = GetMineWorld()) W->bShowLinks = !W->bShowLinks; }
void AMinePlayerController::OnToggleRadius() { if (AMineWorld* W = GetMineWorld()) W->bShowCommRadius = !W->bShowCommRadius; }

void AMinePlayerController::OnToggleDashboard() { if (AMineHUD* Hud = Cast<AMineHUD>(GetHUD())) Hud->ToggleDashboard(); }
void AMinePlayerController::OnToggleMiniMap()   { if (AMineHUD* Hud = Cast<AMineHUD>(GetHUD())) Hud->ToggleMiniMap(); }

void AMinePlayerController::OnFrameMine()
{
	if (AMineCameraPawn* CamPawn = Cast<AMineCameraPawn>(GetPawn())) CamPawn->StopFollowing();
	if (AMineWorld* W = GetMineWorld()) W->FrameWholeMine();
}

void AMinePlayerController::OnBiggerEntities()
{
	if (AMineWorld* W = GetMineWorld())
	{
		W->SetEntityScale(W->EntityScale * 1.25f);
		if (USimLinkSubsystem* Link = GetLink()) Link->AddLog(FString::Printf(TEXT("Entity size x%.2f"), W->EntityScale));
	}
}

void AMinePlayerController::OnSmallerEntities()
{
	if (AMineWorld* W = GetMineWorld())
	{
		W->SetEntityScale(W->EntityScale * 0.8f);
		if (USimLinkSubsystem* Link = GetLink()) Link->AddLog(FString::Printf(TEXT("Entity size x%.2f"), W->EntityScale));
	}
}

void AMinePlayerController::SelectTruckIndex(int32 Index)
{
	AMineWorld* W = GetMineWorld();
	if (!W) return;
	TArray<int32> Ids;
	W->GetTruckIdsSorted(Ids);
	if (Ids.IsValidIndex(Index)) Select(W->FindTruckActor(Ids[Index]));
}

void AMinePlayerController::OnCycleTower()
{
	AMineWorld* W = GetMineWorld();
	USimLinkSubsystem* Link = GetLink();
	if (!W || !Link || Link->GetTowers().Num() == 0) return;
	TowerCycleIndex = (TowerCycleIndex + 1) % Link->GetTowers().Num();
	Select(W->FindTowerActor(Link->GetTowers()[TowerCycleIndex].Id));
}

int32 AMinePlayerController::GetSelectedTruckId() const
{
	const AMineTruck* T = Cast<AMineTruck>(Selected.Get());
	return T ? T->TruckId : -1;
}

FString AMinePlayerController::GetSelectedTowerId() const
{
	const AMineTower* T = Cast<AMineTower>(Selected.Get());
	return T ? T->TowerId : FString();
}

// ─────────────────────────────────────────────────────────────────────────────
//  Commands
// ─────────────────────────────────────────────────────────────────────────────
void AMinePlayerController::Cmd_ToggleHoldSelected()
{
	USimLinkSubsystem* Link = GetLink();
	const AMineTruck* T = Cast<AMineTruck>(Selected.Get());
	if (!Link || !T) return;
	Link->HoldTruck(T->TruckId, !T->State.bHeld);
	Link->AddLog(FString::Printf(TEXT("Sent: %s truck %d"), T->State.bHeld ? TEXT("resume") : TEXT("hold"), T->TruckId));
}

void AMinePlayerController::Cmd_SendSelectedTruckTo(const FString& NodeId)
{
	USimLinkSubsystem* Link = GetLink();
	const AMineTruck* T = Cast<AMineTruck>(Selected.Get());
	if (!Link || !T || NodeId.IsEmpty()) return;
	Link->SendTruckTo(T->TruckId, NodeId);
	Link->AddLog(FString::Printf(TEXT("Sent: truck %d -> %s"), T->TruckId, *NodeId));
}

void AMinePlayerController::Cmd_ToggleSelectedTower()
{
	USimLinkSubsystem* Link = GetLink();
	const AMineTower* T = Cast<AMineTower>(Selected.Get());
	if (!Link || !T) return;
	Link->SetTowerActive(T->TowerId, !T->State.bActive);
	Link->AddLog(FString::Printf(TEXT("Sent: tower %s %s"), *T->TowerId, T->State.bActive ? TEXT("OFF") : TEXT("ON")));
}

// Uses the sim's own commands (reset_tower_battery / reset_batteries / set_battery_rate);
// twin_bridge passes non-twin_ commands straight to sim_core.apply_command().
void AMinePlayerController::Cmd_RechargeTowers()
{
	USimLinkSubsystem* Link = GetLink();
	if (!Link) return;
	if (const AMineTower* T = Cast<AMineTower>(Selected.Get()))
	{
		Link->SendCommandNumber(TEXT("reset_tower_battery"), T->TowerId, 100.f);
		Link->AddLog(FString::Printf(TEXT("Sent: recharge tower %s"), *T->TowerId));
	}
	else
	{
		Link->SendCommandNumber(TEXT("reset_batteries"), TEXT(""), 100.f);
		Link->AddLog(TEXT("Sent: recharge all towers"));
	}
}

float AMinePlayerController::GetDrainRate() const
{
	static const float Rates[] = { 18.f, 6.f, 1.f };
	return Rates[FMath::Clamp(DrainIndex, 0, 2)];
}

void AMinePlayerController::UiAction(FName Action, const FString& Arg)
{
	AMineWorld* W = GetMineWorld();
	if      (Action == TEXT("pause"))          Cmd_TogglePause();
	else if (Action == TEXT("slower"))         Cmd_SlowerSim();
	else if (Action == TEXT("faster"))         Cmd_FasterSim();
	else if (Action == TEXT("recharge_all"))   { Select(nullptr); Cmd_RechargeTowers(); }
	else if (Action == TEXT("tower_recharge")) Cmd_RechargeTowers();
	else if (Action == TEXT("drain"))          Cmd_CycleBatteryDrain();
	else if (Action == TEXT("links"))          OnToggleLinks();
	else if (Action == TEXT("radius"))         OnToggleRadius();
	else if (Action == TEXT("frame"))          OnFrameMine();
	else if (Action == TEXT("hold"))           Cmd_ToggleHoldSelected();
	else if (Action == TEXT("tower_toggle"))   Cmd_ToggleSelectedTower();
	else if (Action == TEXT("follow"))         OnFollow();
	else if (Action == TEXT("clear"))          OnClearSelection();
	else if (Action == TEXT("select_truck") && W) Select(W->FindTruckActor(FCString::Atoi(*Arg)));
	else if (Action == TEXT("select_tower") && W) Select(W->FindTowerActor(Arg));
}

void AMinePlayerController::Cmd_CycleBatteryDrain()
{
	USimLinkSubsystem* Link = GetLink();
	if (!Link) return;
	static const float Rates[] = { 18.f, 6.f, 1.f };
	DrainIndex = (DrainIndex + 1) % 3;
	Link->SendCommandNumber(TEXT("set_battery_rate"), TEXT(""), Rates[DrainIndex]);
	Link->AddLog(FString::Printf(TEXT("Sent: battery drain x%.0f%s"), Rates[DrainIndex], DrainIndex == 0 ? TEXT(" (sim default)") : TEXT("")));
}

void AMinePlayerController::Cmd_GoToCursor()
{
	USimLinkSubsystem* Link = GetLink();
	AMineWorld* W = GetMineWorld();
	if (!Link || !W || !Selected.IsValid()) return;

	FHitResult Hit;
	if (!GetHitResultUnderCursor(ECC_Visibility, false, Hit)) return;

	FString Node;
	if (const AMineTruck* T = Cast<AMineTruck>(Selected.Get()))
	{
		// Trucks are sent to the nearest load/dump zone; the backend's A* plans the route.
		if (W->FindNearestNode(Hit.ImpactPoint, true, Node)) Cmd_SendSelectedTruckTo(Node);
	}
	else if (const AMineTower* Tw = Cast<AMineTower>(Selected.Get()))
	{
		if (W->FindNearestNode(Hit.ImpactPoint, false, Node))
		{
			Link->SendTowerTo(Tw->TowerId, Node);
			Link->AddLog(FString::Printf(TEXT("Sent: tower %s -> node %s"), *Tw->TowerId, *Node));
		}
	}
}

void AMinePlayerController::Cmd_TogglePause()
{
	if (USimLinkSubsystem* Link = GetLink()) Link->SetPaused(!Link->GetStats().bPaused);
}

void AMinePlayerController::Cmd_SetSimSpeed(float Speed)
{
	if (USimLinkSubsystem* Link = GetLink()) Link->SetSimParam(TEXT("sim_speed"), FMath::Clamp(Speed, 0.1f, 10.f));
}

void AMinePlayerController::Cmd_FasterSim() { if (USimLinkSubsystem* L = GetLink()) Cmd_SetSimSpeed(L->GetStats().SimSpeed * 2.f); }
void AMinePlayerController::Cmd_SlowerSim() { if (USimLinkSubsystem* L = GetLink()) Cmd_SetSimSpeed(L->GetStats().SimSpeed * 0.5f); }

// ─────────────────────────────────────────────────────────────────────────────
//  Text
// ─────────────────────────────────────────────────────────────────────────────
FString AMinePlayerController::GetStatusText() const
{
	const USimLinkSubsystem* Link = GetLink();
	if (!Link) return TEXT("No link");
	const FSimStats S = Link->GetStats();
	return FString::Printf(
		TEXT("MINE DIGITAL TWIN   %s  %s\nSim time %.1f s   speed x%.2f%s\nTrucks %d (moving %d)   Towers %d   Avg tower battery %.1f%%"),
		Link->IsConnected() ? TEXT("[LIVE]") : TEXT("[OFFLINE]"), *Link->GetUrl(),
		S.Timestamp, S.SimSpeed, S.bPaused ? TEXT("   PAUSED") : TEXT(""),
		S.TruckCount, S.MovingTrucks, S.TowerCount, S.AvgBatteryPct);
}

FString AMinePlayerController::GetSelectionText() const
{
	const USimLinkSubsystem* Link = GetLink();
	if (!Link) return FString();

	if (const AMineTruck* T = Cast<AMineTruck>(Selected.Get()))
	{
		FTruckState S;
		if (!Link->FindTruck(T->TruckId, S)) return TEXT("Truck (no data)");
		return FString::Printf(
			TEXT("TRUCK %d%s\nState: %s\nHeading to: %s\nSpeed: %.1f km/h\nLoaded: %s (%.1f t)\nMass: %.0f kg\nTower link: %s\nMPC accel %.2f  steer %.1f deg\nPos  %.1f, %.1f, %.1f m\nEst. err %.2f m\n\n[H] hold/resume   [G] send to zone at cursor   [F] follow"),
			S.Id, S.bHeld ? TEXT("  (HELD)") : TEXT(""), *S.OpState, S.TargetNode.IsEmpty() ? TEXT("-") : *S.TargetNode, S.SpeedKmh,
			S.bLoaded ? TEXT("yes") : TEXT("no"), S.PayloadTonnes, S.MassKg,
			S.ConnectedTower.IsEmpty() ? TEXT("none") : *S.ConnectedTower,
			S.MpcAccel, S.MpcSteerDeg, S.Position.X, S.Position.Y, S.Position.Z,
			FVector::Dist(S.Position, S.Estimate));
	}
	if (const AMineTower* Tw = Cast<AMineTower>(Selected.Get()))
	{
		FTowerState S;
		if (!Link->FindTower(Tw->TowerId, S)) return TEXT("Tower (no data)");
		return FString::Printf(
			TEXT("TOWER %s\nBattery: %.1f%%\nActive: %s   Alive: %s\nMoving: %s (%.1f m/s)\nNode: %s -> %s\nComm radius: %.0f m\nTrucks in range: %d\n\n[T] on/off   [G] move to node at cursor   [F] follow"),
			*S.Id, S.BatteryPct, S.bActive ? TEXT("yes") : TEXT("no"), S.bAlive ? TEXT("yes") : TEXT("no"),
			S.bMoving ? TEXT("yes") : TEXT("no"), S.SpeedMs, *S.CurrentNode, *S.TargetNode, S.CommRadiusM, S.TrucksInRange);
	}
	return TEXT("Click a truck or tower (1-9 = trucks, Tab = towers)");
}

FString AMinePlayerController::GetHelpText() const
{
	return TEXT("WASD pan  Q/E rotate  RMB orbit  Wheel zoom  Home/0 whole mine  [ ] size  |  Click select  C clear  F follow  |  H hold truck  T tower on/off  G go to cursor  |  Space pause  +/- sim speed  L links  R radius  |  U dashboard  M map  |  B recharge towers  V battery drain");
}
