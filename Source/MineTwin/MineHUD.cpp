// MineHUD.cpp
#include "MineHUD.h"

#include "MinePlayerController.h"
#include "SimLinkSubsystem.h"
#include "MineWorld.h"
#include "MineEntity.h"
#include "MineCameraPawn.h"
#include "Engine/Canvas.h"
#include "Engine/Engine.h"
#include "Engine/Font.h"
#include "Camera/PlayerCameraManager.h"

namespace
{
	const FLinearColor PanelBg(0.02f, 0.025f, 0.03f, 0.72f);
	const FLinearColor Dim(0.65f, 0.67f, 0.7f);
	const FLinearColor Good(0.35f, 0.95f, 0.45f);
	const FLinearColor Warn(1.f, 0.75f, 0.2f);
	const FLinearColor Bad(1.f, 0.3f, 0.25f);
	const FLinearColor Accent(0.3f, 0.75f, 1.f);
	const FLinearColor MineYellow(1.f, 0.78f, 0.1f);

	FString ShortZone(const FString& Id)
	{
		if (Id.IsEmpty()) return TEXT("-");
		int32 Us = INDEX_NONE;
		const FString Num = Id.FindLastChar(TEXT('_'), Us) ? Id.Mid(Us + 1) : Id;
		if (Id.StartsWith(TEXT("load"))) return TEXT("LOAD ") + Num;
		if (Id.StartsWith(TEXT("dump"))) return TEXT("DUMP ") + Num;
		return Id;
	}
	FLinearColor BatteryColor(float Pct)
	{
		return Pct > 50.f ? Good : (Pct > 20.f ? Warn : Bad);
	}
}

void AMineHUD::Txt(const FString& S, float X, float Y, const FLinearColor& C, float Scale)
{
	DrawText(S, C, X, Y, GEngine->GetSmallFont(), TextScale * Scale);
}

float AMineHUD::TxtW(const FString& S, float Scale)
{
	float TW = 0.f, TH = 0.f;
	GetTextSize(S.IsEmpty() ? TEXT(" ") : S, TW, TH, GEngine->GetSmallFont(), TextScale * Scale);
	return TW;
}

float AMineHUD::DrawPanel(const FString& Text, float X, float Y, bool bAlignRight, const FLinearColor& Color)
{
	if (!Canvas || Text.IsEmpty()) return Y;
	UFont* Font = GEngine->GetSmallFont();

	TArray<FString> Lines;
	Text.ParseIntoArray(Lines, TEXT("\n"), false);

	float MaxW = 0.f, LineH = 0.f;
	for (const FString& L : Lines)
	{
		float LW = 0.f, LH = 0.f;
		GetTextSize(L.IsEmpty() ? TEXT(" ") : L, LW, LH, Font, TextScale);
		MaxW = FMath::Max(MaxW, LW);
		LineH = FMath::Max(LineH, LH);
	}
	const float Pad = 10.f;
	const float BoxW = MaxW + Pad * 2.f, BoxH = LineH * Lines.Num() + Pad * 2.f;
	const float Left = bAlignRight ? X - BoxW : X;

	DrawRect(PanelBg, Left, Y, BoxW, BoxH);
	for (int32 i = 0; i < Lines.Num(); ++i)
	{
		DrawText(Lines[i], Color, Left + Pad, Y + Pad + i * LineH, Font, TextScale);
	}
	return Y + BoxH;
}

// ─────────────────────────────────────────────────────────────────────────────
//  Clickable UI
// ─────────────────────────────────────────────────────────────────────────────
bool AMineHUD::IsHover(float X, float Y, float W, float H) const
{
	return MouseNow.X >= X && MouseNow.X <= X + W && MouseNow.Y >= Y && MouseNow.Y <= Y + H;
}

void AMineHUD::AddHit(float X, float Y, float W, float H, FName Action, const FString& Arg)
{
	Hits.Add({ FVector2f(X, Y), FVector2f(X + W, Y + H), Action, Arg });
}

float AMineHUD::Button(const FString& Label, float X, float Y, FName Action, const FLinearColor& Color, bool bActive, const FString& Arg)
{
	const float W = TxtW(Label, 0.95f) + 20.f, H = 24.f * TextScale;
	const bool bHover = IsHover(X, Y, W, H);
	DrawRect(bHover ? FLinearColor(0.18f, 0.2f, 0.24f, 0.92f) : PanelBg, X, Y, W, H);
	DrawRect(bActive ? Color : Color * FLinearColor(1, 1, 1, 0.35f), X, Y + H - 3.f, W, 3.f);
	Txt(Label, X + 10.f, Y + 4.f * TextScale, bHover || bActive ? FLinearColor::White : Dim, 0.95f);
	AddHit(X, Y, W, H, Action, Arg);
	return W;
}

void AMineHUD::DrawControlBar(float CenterX, float Y)
{
	const AMinePlayerController* PC = Cast<AMinePlayerController>(PlayerOwner);
	const USimLinkSubsystem* Link = PC ? PC->GetLink() : nullptr;
	const AMineWorld* MW = PC ? PC->GetMineWorld() : nullptr;
	if (!Link) return;
	const FSimStats S = Link->GetStats();

	struct FB { FString Label; FName Action; FLinearColor Color; bool bOn; };
	const TArray<FB> Btns = {
		{ S.bPaused ? TEXT("RESUME") : TEXT("PAUSE"), TEXT("pause"), Warn, S.bPaused },
		{ TEXT("SLOWER"), TEXT("slower"), Accent, false },
		{ FString::Printf(TEXT("x%.2g"), S.SimSpeed), NAME_None, Accent, true },
		{ TEXT("FASTER"), TEXT("faster"), Accent, false },
		{ TEXT("RECHARGE TOWERS"), TEXT("recharge_all"), Good, false },
		{ FString::Printf(TEXT("DRAIN x%.0f"), PC->GetDrainRate()), TEXT("drain"), Warn, false },
		{ TEXT("LINKS"), TEXT("links"), Accent, MW && MW->bShowLinks },
		{ TEXT("RADIUS"), TEXT("radius"), Good, MW && MW->bShowCommRadius },
		{ TEXT("WHOLE MINE"), TEXT("frame"), Accent, false },
	};
	float Total = 0.f;
	for (const FB& B : Btns) Total += TxtW(B.Label, 0.95f) + 20.f + 6.f;
	float X = CenterX - Total * 0.5f;
	for (const FB& B : Btns) X += Button(B.Label, X, Y, B.Action, B.Color, B.bOn) + 6.f;
}

void AMineHUD::DrawContextButtons(float RightX, float Y)
{
	const AMinePlayerController* PC = Cast<AMinePlayerController>(PlayerOwner);
	if (!PC) return;
	TArray<TPair<FString, FName>> Btns;
	auto AddBtn = [&Btns](const TCHAR* L, const TCHAR* A) { Btns.Emplace(FString(L), FName(A)); };
	FLinearColor C = Accent;
	if (const AMineTruck* T = Cast<AMineTruck>(PC->GetSelected()))
	{
		AddBtn(T->State.bHeld ? TEXT("RESUME TRUCK") : TEXT("HOLD TRUCK"), TEXT("hold"));
		AddBtn(TEXT("FOLLOW"), TEXT("follow"));
		AddBtn(TEXT("CLEAR"), TEXT("clear"));
		C = MineYellow;
	}
	else if (const AMineTower* Tw = Cast<AMineTower>(PC->GetSelected()))
	{
		AddBtn(Tw->State.bActive ? TEXT("TURN OFF") : TEXT("TURN ON"), TEXT("tower_toggle"));
		AddBtn(TEXT("RECHARGE"), TEXT("tower_recharge"));
		AddBtn(TEXT("FOLLOW"), TEXT("follow"));
		AddBtn(TEXT("CLEAR"), TEXT("clear"));
		C = Good;
	}
	if (Btns.Num() == 0) return;
	float Total = 0.f;
	for (const auto& B : Btns) Total += TxtW(B.Key, 0.95f) + 20.f + 6.f;
	float X = RightX - Total + 6.f;
	for (const auto& B : Btns) X += Button(B.Key, X, Y, B.Value, C) + 6.f;
}

bool AMineHUD::HandleClick(const FVector2D& Mouse)
{
	const FVector2f M(float(Mouse.X), float(Mouse.Y));
	for (int32 i = Hits.Num() - 1; i >= 0; --i)
	{
		const FUiHit& Hit = Hits[i];
		if (M.X < Hit.Min.X || M.X > Hit.Max.X || M.Y < Hit.Min.Y || M.Y > Hit.Max.Y) continue;
		if (Hit.Action.IsNone()) return true;   // label-only box: swallow the click

		if (Hit.Action == TEXT("map"))
		{
			// Screen -> sim metres -> world; move the camera focus there.
			AMinePlayerController* PC = Cast<AMinePlayerController>(PlayerOwner);
			AMineWorld* MW = PC ? PC->GetMineWorld() : nullptr;
			AMineCameraPawn* CamPawn = PC ? Cast<AMineCameraPawn>(PC->GetPawn()) : nullptr;
			if (bMapValid && MW && CamPawn)
			{
				const float SimY = MapMinY + (M.X - MapOffX) / MapPxPerM;
				const float SimX = MapMaxX - (M.Y - MapOffY) / MapPxPerM;
				const FVector Cur = MW->WorldToSim(CamPawn->GetActorLocation());
				const FVector World = MW->SimToWorld(FVector(SimX, SimY, Cur.Z));
				CamPawn->StopFollowing();
				CamPawn->SetActorLocation(World);
			}
			return true;
		}
		if (AMinePlayerController* PC = Cast<AMinePlayerController>(PlayerOwner)) PC->UiAction(Hit.Action, Hit.Arg);
		return true;
	}
	return false;
}

// ─────────────────────────────────────────────────────────────────────────────
//  KPIs from telemetry transitions
// ─────────────────────────────────────────────────────────────────────────────
void AMineHUD::UpdateKpis(const USimLinkSubsystem* Link)
{
	if (Link->GetFrameCount() == LastFrame) return;
	LastFrame = Link->GetFrameCount();
	const float Now = Link->GetStats().Timestamp;
	if (FirstSimTime < 0.f && Now > 0.f) FirstSimTime = Now;

	for (const FTruckState& T : Link->GetTrucks())
	{
		const bool* Was = WasLoaded.Find(T.Id);
		if (Was)
		{
			if (!*Was && T.bLoaded)
			{
				++Loads;
				if (const float* Prev = LastLoadTime.Find(T.Id))
				{
					const float Cycle = Now - *Prev;
					if (Cycle > 1.f) { CycleSum += Cycle; ++CycleCount; }
				}
				LastLoadTime.Add(T.Id, Now);
			}
			else if (*Was && !T.bLoaded)
			{
				++Dumps;
				TonnesMoved += LastPayload.FindRef(T.Id);
			}
		}
		if (T.bLoaded && T.PayloadTonnes > 0.f) LastPayload.Add(T.Id, T.PayloadTonnes);
		WasLoaded.Add(T.Id, T.bLoaded);
	}
}

float AMineHUD::DrawKpiCards(const USimLinkSubsystem* Link, float Left, float Y)
{
	const TArray<FTruckState>& Trucks = Link->GetTrucks();
	int32 Linked = 0;
	for (const FTruckState& T : Trucks) if (!T.ConnectedTower.IsEmpty()) ++Linked;
	const float Coverage = Trucks.Num() > 0 ? 100.f * Linked / Trucks.Num() : 0.f;
	const float Hours = FMath::Max(1.f / 60.f, (Link->GetStats().Timestamp - FMath::Max(0.f, FirstSimTime)) / 3600.f);
	const float Tph = TonnesMoved / Hours;
	const float AvgCycleMin = CycleCount > 0 ? CycleSum / CycleCount / 60.f : 0.f;

	struct FCard { FString Title; FString Value; FLinearColor Color; };
	const TArray<FCard> Cards = {
		{ TEXT("LOADS"),         FString::FromInt(Loads), MineYellow },
		{ TEXT("DUMPS"),         FString::FromInt(Dumps), MineYellow },
		{ TEXT("COAL MOVED"),    FString::Printf(TEXT("%.0f t"), TonnesMoved), FLinearColor::White },
		{ TEXT("THROUGHPUT"),    FString::Printf(TEXT("%.0f t/h"), Tph), FLinearColor::White },
		{ TEXT("AVG CYCLE"),     CycleCount > 0 ? FString::Printf(TEXT("%.1f min"), AvgCycleMin) : FString(TEXT("-")), FLinearColor::White },
		{ TEXT("RADIO COVERAGE"),FString::Printf(TEXT("%.0f%%"), Coverage), Coverage >= 80.f ? Good : (Coverage >= 50.f ? Warn : Bad) },
	};
	// 3 x 2 grid, same width as the tables below it.
	const float Gap = 6.f, PanelW = 430.f * TextScale;
	const float CardW = (PanelW - 2.f * Gap) / 3.f, CardH = 52.f * TextScale;
	for (int32 i = 0; i < Cards.Num(); ++i)
	{
		const FCard& C = Cards[i];
		const float CX = Left + (i % 3) * (CardW + Gap);
		const float CY = Y + (i / 3) * (CardH + Gap);
		DrawRect(PanelBg, CX, CY, CardW, CardH);
		DrawRect(C.Color * FLinearColor(1, 1, 1, 0.9f), CX, CY, CardW, 3.f);
		Txt(C.Title, CX + 8.f, CY + 7.f, Dim, 0.8f);
		Txt(C.Value, CX + 8.f, CY + 22.f * TextScale, C.Color, 1.4f);
	}
	return Y + 2.f * CardH + Gap;
}

// ─────────────────────────────────────────────────────────────────────────────
//  Fleet + tower tables
// ─────────────────────────────────────────────────────────────────────────────
float AMineHUD::DrawFleet(const USimLinkSubsystem* Link, float X, float Y)
{
	TArray<FTruckState> Trucks = Link->GetTrucks();
	Trucks.Sort([](const FTruckState& A, const FTruckState& B) { return A.Id < B.Id; });
	const float Row = 18.f * TextScale, PanelW = 430.f * TextScale;
	const float PanelH = Row * (Trucks.Num() + 2) + 12.f;
	DrawRect(PanelBg, X, Y, PanelW, PanelH);
	AddHit(X, Y, PanelW, PanelH, NAME_None);
	Txt(TEXT("FLEET  (click a row to select)"), X + 10.f, Y + 6.f, Accent);
	float CY = Y + 6.f + Row;
	const float C1 = X + 10.f, C2 = X + 60.f * TextScale, C3 = X + 150.f * TextScale, C4 = X + 230.f * TextScale, C5 = X + 340.f * TextScale;
	Txt(TEXT("ID"), C1, CY, Dim, 0.85f); Txt(TEXT("STATE"), C2, CY, Dim, 0.85f); Txt(TEXT("SPEED"), C3, CY, Dim, 0.85f);
	Txt(TEXT("HEADING TO"), C4, CY, Dim, 0.85f); Txt(TEXT("RADIO"), C5, CY, Dim, 0.85f);
	for (const FTruckState& T : Trucks)
	{
		CY += Row;
		const AMinePlayerController* OwnerPC = Cast<AMinePlayerController>(PlayerOwner);
		const AMineTruck* SelTruck = OwnerPC ? Cast<AMineTruck>(OwnerPC->GetSelected()) : nullptr;
		const bool bSel = SelTruck && SelTruck->TruckId == T.Id;
		if (bSel || IsHover(X, CY, PanelW, Row)) DrawRect(FLinearColor(1.f, 0.8f, 0.1f, bSel ? 0.18f : 0.08f), X, CY, PanelW, Row);
		AddHit(X, CY, PanelW, Row, TEXT("select_truck"), FString::FromInt(T.Id));
		const FString StateS = T.bHeld ? TEXT("HELD") : (T.bLoaded ? TEXT("LOADED") : TEXT("EMPTY"));
		const FLinearColor StateC = T.bHeld ? Bad : (T.bLoaded ? MineYellow : FLinearColor::White);
		DrawRect(StateC, C1, CY + 4.f, 6.f, Row - 8.f);
		Txt(FString::Printf(TEXT("T%d"), T.Id), C1 + 12.f, CY, FLinearColor::White);
		Txt(StateS, C2, CY, StateC);
		Txt(FString::Printf(TEXT("%.0f km/h"), T.SpeedKmh), C3, CY, T.SpeedKmh < 1.f ? Dim : FLinearColor::White);
		Txt(ShortZone(T.TargetNode), C4, CY, FLinearColor::White);
		Txt(T.ConnectedTower.IsEmpty() ? FString(TEXT("no link")) : FString(TEXT("tower ")) + T.ConnectedTower, C5, CY, T.ConnectedTower.IsEmpty() ? Bad : Good);
	}
	return Y + PanelH;
}

float AMineHUD::DrawTowers(const USimLinkSubsystem* Link, float X, float Y)
{
	TArray<FTowerState> Towers = Link->GetTowers();
	Towers.Sort([](const FTowerState& A, const FTowerState& B) { return A.Id < B.Id; });
	const float Row = 18.f * TextScale, PanelW = 430.f * TextScale;
	const float PanelH = Row * (Towers.Num() + 2) + 12.f;
	DrawRect(PanelBg, X, Y, PanelW, PanelH);
	AddHit(X, Y, PanelW, PanelH, NAME_None);
	Txt(TEXT("RADIO TOWERS"), X + 10.f, Y + 6.f, Accent);
	float CY = Y + 6.f + Row;
	const float C1 = X + 10.f, C2 = X + 60.f * TextScale, C3 = X + 230.f * TextScale, C4 = X + 340.f * TextScale;
	Txt(TEXT("ID"), C1, CY, Dim, 0.85f); Txt(TEXT("BATTERY"), C2, CY, Dim, 0.85f); Txt(TEXT("STATUS"), C3, CY, Dim, 0.85f); Txt(TEXT("TRUCKS"), C4, CY, Dim, 0.85f);
	for (const FTowerState& T : Towers)
	{
		CY += Row;
		const AMinePlayerController* OwnerPC = Cast<AMinePlayerController>(PlayerOwner);
		const AMineTower* SelTower = OwnerPC ? Cast<AMineTower>(OwnerPC->GetSelected()) : nullptr;
		const bool bSel = SelTower && SelTower->TowerId == T.Id;
		if (bSel || IsHover(X, CY, PanelW, Row)) DrawRect(FLinearColor(0.3f, 1.f, 0.5f, bSel ? 0.16f : 0.07f), X, CY, PanelW, Row);
		AddHit(X, CY, PanelW, Row, TEXT("select_tower"), T.Id);
		Txt(T.Id, C1, CY, FLinearColor::White);
		const float BarW = 110.f * TextScale, BarH = Row - 8.f;
		const float Pct = FMath::Clamp(T.BatteryPct, 0.f, 100.f);
		DrawRect(FLinearColor(0.15f, 0.15f, 0.17f, 1.f), C2, CY + 4.f, BarW, BarH);
		DrawRect(BatteryColor(Pct), C2, CY + 4.f, BarW * Pct / 100.f, BarH);
		Txt(FString::Printf(TEXT("%.0f%%"), Pct), C2 + BarW + 6.f, CY, BatteryColor(Pct), 0.9f);
		const FString St = !T.bAlive ? TEXT("DEAD") : (!T.bActive ? TEXT("OFF") : (T.bMoving ? TEXT("MOVING") : TEXT("ON")));
		Txt(St, C3, CY, !T.bAlive ? Bad : (!T.bActive ? Dim : (T.bMoving ? Warn : Good)));
		Txt(FString::FromInt(T.TrucksInRange), C4, CY, FLinearColor::White);
	}
	return Y + PanelH;
}

// ─────────────────────────────────────────────────────────────────────────────
//  Mini-map (top view, north = +X up, like the editor's Top view)
// ─────────────────────────────────────────────────────────────────────────────
void AMineHUD::DrawMiniMap(const USimLinkSubsystem* Link, float X, float Y, float Size)
{
	const FMapData& Map = Link->GetMap();
	if (!Map.bReceived) return;
	const FVector2f Min(float(Map.BoundsMin.X), float(Map.BoundsMin.Y)), Max(float(Map.BoundsMax.X), float(Map.BoundsMax.Y));
	const float SpanX = FMath::Max(1.f, Max.X - Min.X), SpanY = FMath::Max(1.f, Max.Y - Min.Y);
	const float Pad = 10.f;
	const float Inner = Size - Pad * 2.f;
	const float PxPerM = Inner / FMath::Max(SpanX, SpanY);
	// screen x <- sim Y, screen y <- -sim X
	const float OffX = X + Pad + (Inner - SpanY * PxPerM) * 0.5f;
	const float OffY = Y + Pad + (Inner - SpanX * PxPerM) * 0.5f;
	auto ToScreen = [&](double SX, double SY) { return FVector2f(OffX + (float(SY) - Min.Y) * PxPerM, OffY + (Max.X - float(SX)) * PxPerM); };

	DrawRect(PanelBg, X, Y, Size, Size);
	Txt(TEXT("MAP  (click to jump)"), X + 8.f, Y + 4.f, Accent, 0.85f);
	AddHit(X, Y, Size, Size, TEXT("map"));
	bMapValid = true; MapOffX = OffX; MapOffY = OffY; MapPxPerM = PxPerM; MapMinY = Min.Y; MapMaxX = Max.X;

	const FLinearColor RoadC(0.55f, 0.52f, 0.48f, 0.9f);
	for (const FRoadPolyline& R : Map.Roads)
	{
		for (int32 i = 2; i < R.Points.Num(); i += 2)
		{
			const FVector2f A = ToScreen(R.Points[i - 2].X, R.Points[i - 2].Y), B = ToScreen(R.Points[i].X, R.Points[i].Y);
			DrawLine(A.X, A.Y, B.X, B.Y, RoadC, 1.f);
		}
	}
	auto Dot = [&](const FVector2f& P, float R, const FLinearColor& C) { DrawRect(C, P.X - R, P.Y - R, R * 2.f, R * 2.f); };
	for (const FString& Z : Map.LoadZones) if (const FVector* P = Map.Nodes.Find(Z)) Dot(ToScreen(P->X, P->Y), 3.f, FLinearColor(0.2f, 0.85f, 0.3f));
	for (const FString& Z : Map.DumpZones) if (const FVector* P = Map.Nodes.Find(Z)) Dot(ToScreen(P->X, P->Y), 3.f, FLinearColor(0.35f, 0.55f, 1.f));

	for (const FTowerState& T : Link->GetTowers())
	{
		const FVector2f C = ToScreen(T.Position.X, T.Position.Y);
		const float R = T.CommRadiusM * PxPerM;
		const FLinearColor RC = T.bActive ? FLinearColor(0.2f, 1.f, 0.5f, 0.6f) : FLinearColor(0.5f, 0.5f, 0.5f, 0.5f);
		for (int32 k = 0; k < 32 && R > 2.f; ++k)
		{
			const float A0 = 2.f * PI * k / 32.f, A1 = 2.f * PI * (k + 1) / 32.f;
			DrawLine(C.X + R * FMath::Cos(A0), C.Y + R * FMath::Sin(A0), C.X + R * FMath::Cos(A1), C.Y + R * FMath::Sin(A1), RC, 1.f);
		}
		Dot(C, 4.f, BatteryColor(T.BatteryPct));
	}
	for (const FTruckState& T : Link->GetTrucks())
	{
		Dot(ToScreen(T.Position.X, T.Position.Y), 4.f, T.bHeld ? Bad : (T.bLoaded ? MineYellow : FLinearColor::White));
	}

	// Camera marker: where you are looking from.
	const AMinePlayerController* PC = Cast<AMinePlayerController>(PlayerOwner);
	const AMineWorld* MW = PC ? PC->GetMineWorld() : nullptr;
	if (MW && PlayerOwner->PlayerCameraManager)
	{
		const FVector Focus = PlayerOwner->GetPawn() ? PlayerOwner->GetPawn()->GetActorLocation() : PlayerOwner->PlayerCameraManager->GetCameraLocation();
		const FVector Sim = MW->WorldToSim(Focus);
		const FVector2f C = ToScreen(Sim.X, Sim.Y);
		const float Yaw = FMath::DegreesToRadians(float(PlayerOwner->PlayerCameraManager->GetCameraRotation().Yaw));
		// world +X is up on the map (-y), world +Y is right (+x)
		const FVector2f Dir(FMath::Sin(Yaw), -FMath::Cos(Yaw));
		const FVector2f Side(-Dir.Y, Dir.X);
		const FVector2f Tip = C + Dir * 10.f, L = C - Dir * 5.f + Side * 6.f, Rt = C - Dir * 5.f - Side * 6.f;
		if (C.X > X && C.X < X + Size && C.Y > Y && C.Y < Y + Size)
		{
			DrawLine(Tip.X, Tip.Y, L.X, L.Y, Accent, 2.f);
			DrawLine(L.X, L.Y, Rt.X, Rt.Y, Accent, 2.f);
			DrawLine(Rt.X, Rt.Y, Tip.X, Tip.Y, Accent, 2.f);
		}
	}
}

// ─────────────────────────────────────────────────────────────────────────────
void AMineHUD::DrawHUD()
{
	Super::DrawHUD();
	if (!bDrawPanels || !Canvas) return;

	const AMinePlayerController* PC = Cast<AMinePlayerController>(GetOwningPlayerController());
	if (!PC) return;
	const USimLinkSubsystem* Link = PC->GetLink();

	const float SW = Canvas->ClipX, SH = Canvas->ClipY;
	const bool bLive = Link && Link->IsConnected();

	Hits.Reset();
	bMapValid = false;
	float MX = -1.f, MY = -1.f;
	MouseNow = PlayerOwner && PlayerOwner->GetMousePosition(MX, MY) ? FVector2f(MX, MY) : FVector2f(-1.f, -1.f);

	DrawPanel(PC->GetStatusText(), 20.f, 20.f, false, bLive ? FLinearColor(0.6f, 1.f, 0.6f) : FLinearColor(1.f, 0.4f, 0.4f));
	const float SelBottom = DrawPanel(PC->GetSelectionText(), SW - 20.f, 20.f, true, FLinearColor::White);
	if (PC->GetSelected()) DrawContextButtons(SW - 20.f, SelBottom + 6.f);

	float LeftY = 20.f + 70.f * TextScale;
	if (Link)
	{
		UpdateKpis(Link);
		if (bShowDashboard)
		{
			LeftY = DrawKpiCards(Link, 20.f, LeftY) + 8.f;
			LeftY = DrawFleet(Link, 20.f, LeftY) + 10.f;
			LeftY = DrawTowers(Link, 20.f, LeftY) + 10.f;
		}
		if (bShowMiniMap) DrawMiniMap(Link, SW - 20.f - MiniMapSize, SH - 100.f - 34.f * TextScale - MiniMapSize, MiniMapSize);
		DrawPanel(Link->GetEventLogText(), 20.f, FMath::Max(LeftY, SH * 0.62f), false, FLinearColor(1.f, 0.9f, 0.6f));
	}
	if (bShowDashboard) DrawControlBar(SW * 0.5f, SH - 50.f - 34.f * TextScale);
	DrawPanel(PC->GetHelpText(), 20.f, SH - 50.f, false, FLinearColor(0.8f, 0.8f, 0.8f));
}
