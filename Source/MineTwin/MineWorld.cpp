// MineWorld.cpp
#include "MineWorld.h"

#include "SimLinkSubsystem.h"
#include "MineEntity.h"
#include "MineProps.h"
#include "MineCameraPawn.h"
#include "ProceduralMeshComponent.h"
#include "Components/InstancedStaticMeshComponent.h"
#include "Components/TextRenderComponent.h"
#include "Materials/MaterialInterface.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Engine/StaticMesh.h"
#include "Engine/GameInstance.h"
#include "Engine/World.h"
#include "Kismet/GameplayStatics.h"
#include "Camera/PlayerCameraManager.h"
#include "UObject/ConstructorHelpers.h"
#include "DrawDebugHelpers.h"
#include "EngineUtils.h"
#include "Engine/DirectionalLight.h"
#include "Components/DirectionalLightComponent.h"
#include "Engine/ExponentialHeightFog.h"
#include "Components/ExponentialHeightFogComponent.h"

namespace
{
	// Adds a quad facing BOTH ways, so we never have to care about triangle winding.
	void AddQuad(TArray<int32>& Tris, int32 A, int32 B, int32 C, int32 D)
	{
		Tris.Append({ A, B, C,  A, C, B,  B, D, C,  B, C, D });
	}

	// Cheap repeatable 2D value noise in [0,1] (no textures needed).
	float Hash2(int32 X, int32 Y)
	{
		uint32 H = uint32(X) * 374761393u + uint32(Y) * 668265263u;
		H = (H ^ (H >> 13)) * 1274126177u;
		return float((H ^ (H >> 16)) & 0xFFFF) / 65535.f;
	}
	float ValueNoise(float X, float Y)
	{
		const int32 IX = FMath::FloorToInt(X), IY = FMath::FloorToInt(Y);
		const float FX = X - IX, FY = Y - IY;
		const float SX = FX * FX * (3 - 2 * FX), SY = FY * FY * (3 - 2 * FY);
		return FMath::Lerp(FMath::Lerp(Hash2(IX, IY), Hash2(IX + 1, IY), SX), FMath::Lerp(Hash2(IX, IY + 1), Hash2(IX + 1, IY + 1), SX), SY);
	}

	// Colour of open-cut ground: dusty topsoil up top, grey-brown rock on steep bench faces,
	// black coal on the pit floor, with a little noise so it does not look like a gradient.
	FLinearColor MineGroundColor(float Height01, float Slope01, float WX, float WY)
	{
		const FLinearColor Topsoil(0.42f, 0.33f, 0.22f);
		const FLinearColor Dust(0.55f, 0.47f, 0.36f);
		const FLinearColor Rock(0.30f, 0.27f, 0.24f);
		const FLinearColor Coal(0.045f, 0.04f, 0.04f);

		const float N1 = ValueNoise(WX / 4000.f, WY / 4000.f);      // ~40 m patches
		const float N2 = ValueNoise(WX / 900.f + 17.f, WY / 900.f);  // ~9 m grain
		FLinearColor C = FMath::Lerp(Topsoil, Dust, N1);

		// Coal seam: the lowest ~25% of the pit.
		const float CoalW = 1.f - FMath::SmoothStep(0.12f, 0.30f, Height01);
		C = FMath::Lerp(C, Coal, CoalW);

		// Bench faces: steep ground shows bare rock.
		const float RockW = FMath::SmoothStep(0.25f, 0.6f, Slope01);
		C = FMath::Lerp(C, FMath::Lerp(Rock, Coal, CoalW * 0.6f), RockW);

		// Horizontal strata stripes on the faces.
		const float Strata = 0.85f + 0.15f * FMath::Sin(Height01 * 60.f);
		C *= FMath::Lerp(1.f, Strata, RockW);

		C *= 0.88f + 0.24f * N2;
		C.A = 1.f;
		return C;
	}
}

AMineWorld::AMineWorld()
{
	PrimaryActorTick.bCanEverTick = true;

	Root = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
	SetRootComponent(Root);

	GroundMesh = CreateDefaultSubobject<UProceduralMeshComponent>(TEXT("Ground"));
	GroundMesh->SetupAttachment(Root);
	GroundMesh->SetCollisionEnabled(ECollisionEnabled::QueryOnly);
	GroundMesh->SetCollisionResponseToAllChannels(ECR_Block);

	RoadMesh = CreateDefaultSubobject<UProceduralMeshComponent>(TEXT("Roads"));
	RoadMesh->SetupAttachment(Root);
	RoadMesh->SetCollisionEnabled(ECollisionEnabled::NoCollision);

	LoadZoneMarkers = CreateDefaultSubobject<UInstancedStaticMeshComponent>(TEXT("LoadZones"));
	LoadZoneMarkers->SetupAttachment(Root);
	LoadZoneMarkers->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	DumpZoneMarkers = CreateDefaultSubobject<UInstancedStaticMeshComponent>(TEXT("DumpZones"));
	DumpZoneMarkers->SetupAttachment(Root);
	DumpZoneMarkers->SetCollisionEnabled(ECollisionEnabled::NoCollision);

	static ConstructorHelpers::FObjectFinder<UStaticMesh> Cyl(TEXT("/Engine/BasicShapes/Cylinder.Cylinder"));
	static ConstructorHelpers::FObjectFinder<UMaterialInterface> ShapeMat(TEXT("/Engine/BasicShapes/BasicShapeMaterial.BasicShapeMaterial"));
	static ConstructorHelpers::FObjectFinder<UMaterialInterface> VertexMat(TEXT("/Engine/EngineDebugMaterials/VertexColorMaterial.VertexColorMaterial"));
	if (Cyl.Succeeded())
	{
		LoadZoneMarkers->SetStaticMesh(Cyl.Object);
		DumpZoneMarkers->SetStaticMesh(Cyl.Object);
	}
	if (ShapeMat.Succeeded())
	{
		LoadZoneMarkers->SetMaterial(0, ShapeMat.Object);
		DumpZoneMarkers->SetMaterial(0, ShapeMat.Object);
	}
	if (VertexMat.Succeeded()) GroundMaterial = VertexMat.Object;   // replace with your own lit M_VertexColor on Day 6

	TruckClass = AMineTruck::StaticClass();
	TowerClass = AMineTower::StaticClass();
}

void AMineWorld::BeginPlay()
{
	Super::BeginPlay();
	SetActorLocationAndRotation(FVector::ZeroVector, FRotator::ZeroRotator);   // procedural meshes are built in world units

	// Prefer the lit vertex-colour material if it exists in the project (falls back to the unlit debug one).
	if (!LitGroundMaterialPath.IsEmpty())
	{
		if (UMaterialInterface* Lit = LoadObject<UMaterialInterface>(nullptr, *LitGroundMaterialPath, nullptr, LOAD_NoWarn | LOAD_Quiet))
		{
			GroundMaterial = Lit;
		}
	}

	if (UMaterialInstanceDynamic* M = LoadZoneMarkers->CreateDynamicMaterialInstance(0)) M->SetVectorParameterValue(TEXT("Color"), FLinearColor(0.1f, 0.8f, 0.2f));
	if (UMaterialInstanceDynamic* M = DumpZoneMarkers->CreateDynamicMaterialInstance(0)) M->SetVectorParameterValue(TEXT("Color"), FLinearColor(0.2f, 0.4f, 1.f));

	SetupAtmosphere();

	if (USimLinkSubsystem* Link = GetLink())
	{
		if (!Link->IsConnected()) Link->Connect(ServerUrl);
	}
}

// Low warm sun for long shadows down the benches, plus a light dust haze over the pit.
void AMineWorld::SetupAtmosphere()
{
	UWorld* W = GetWorld();
	if (!W) return;

	for (TActorIterator<ADirectionalLight> It(W); It; ++It)
	{
		if (UDirectionalLightComponent* Sun = Cast<UDirectionalLightComponent>(It->GetLightComponent()))
		{
			Sun->SetMobility(EComponentMobility::Movable);
			Sun->SetWorldRotation(FRotator(SunPitchDeg, SunYawDeg, 0.f));
			Sun->SetIntensity(8.f);
			Sun->SetLightColor(FLinearColor(1.f, 0.93f, 0.82f));
			Sun->SetCastShadows(true);
			Sun->SetDynamicShadowDistanceMovableLight(GetMapExtentWorld() * 3.f + 200000.f);
		}
		break;
	}

	if (!bDustHaze) return;
	AExponentialHeightFog* Fog = nullptr;
	for (TActorIterator<AExponentialHeightFog> It(W); It; ++It) { Fog = *It; break; }
	if (!Fog) Fog = W->SpawnActor<AExponentialHeightFog>(FVector::ZeroVector, FRotator::ZeroRotator);
	if (Fog)
	{
		if (UExponentialHeightFogComponent* F = Fog->GetComponent())
		{
			// Thin haze only: far terrain softens a little, the pit stays clear.
			F->SetFogDensity(DustHazeDensity);
			F->SetFogHeightFalloff(0.2f);
			F->SetFogMaxOpacity(0.35f);
			F->SetFogInscatteringColor(FLinearColor(0.42f, 0.38f, 0.33f));
			F->SetStartDistance(60000.f);
		}
	}
}

USimLinkSubsystem* AMineWorld::GetLink() const
{
	const UGameInstance* GI = GetGameInstance();
	return GI ? GI->GetSubsystem<USimLinkSubsystem>() : nullptr;
}

// ─────────────────────────────────────────────────────────────────────────────
//  Coordinate conversion - the ONE place sim space becomes Unreal space
// ─────────────────────────────────────────────────────────────────────────────
FVector AMineWorld::SimToWorld(const FVector& Sim) const
{
	FVector W = (Sim - Origin) * WorldScale;
	if (bFlipY) W.Y = -W.Y;
	return W;
}

FVector AMineWorld::WorldToSim(const FVector& World) const
{
	FVector W = World;
	if (bFlipY) W.Y = -W.Y;
	return W / WorldScale + Origin;
}

// Pitch/roll so a truck sits on the slope: sample the sim terrain 6 m ahead/behind and 3 m left/right.
void AMineWorld::GroundTilt(const FVector& WorldLoc, float YawDeg, float& OutPitch, float& OutRoll) const
{
	OutPitch = OutRoll = 0.f;
	const USimLinkSubsystem* Link = GetLink();
	if (!Link || !Link->GetTerrain().bReceived) return;
	const FTerrainGrid& G = Link->GetTerrain();
	const FRotator Yaw(0.f, YawDeg, 0.f);
	const FVector Fwd = Yaw.RotateVector(FVector::ForwardVector);
	const FVector Right = Yaw.RotateVector(FVector::RightVector);
	auto H = [&](const FVector& W, float& Out) -> bool
	{
		const FVector S = WorldToSim(W);
		float Z;
		if (!G.Sample(S.X, S.Y, Z)) return false;
		Out = SimToWorld(FVector(S.X, S.Y, Z)).Z;
		return true;
	};
	const float L = 600.f, Wd = 300.f;
	float Zf, Zb, Zl, Zr;
	if (H(WorldLoc + Fwd * L, Zf) && H(WorldLoc - Fwd * L, Zb))
		OutPitch = FMath::Clamp(FMath::RadiansToDegrees(FMath::Atan2(Zf - Zb, 2.f * L)), -20.f, 20.f);
	if (H(WorldLoc - Right * Wd, Zl) && H(WorldLoc + Right * Wd, Zr))
		OutRoll = FMath::Clamp(FMath::RadiansToDegrees(FMath::Atan2(Zl - Zr, 2.f * Wd)), -15.f, 15.f);
}

float AMineWorld::SimYawToWorld(float AngleRad) const
{
	float Deg = FMath::RadiansToDegrees(AngleRad);
	if (bFlipY) Deg = -Deg;
	return Deg + TruckYawOffsetDeg;
}

float AMineWorld::GetMapExtentWorld() const
{
	const USimLinkSubsystem* Link = GetLink();
	if (!Link || !Link->GetMap().bReceived) return 50000.f;
	const FVector Size = (Link->GetMap().BoundsMax - Link->GetMap().BoundsMin) * WorldScale;
	return FMath::Max3(Size.X, Size.Y, 10000.0);
}

// ─────────────────────────────────────────────────────────────────────────────
//  Tick: build once data arrives, then sync every telemetry frame
// ─────────────────────────────────────────────────────────────────────────────
void AMineWorld::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);
	USimLinkSubsystem* Link = GetLink();
	if (!Link) return;

	const FMapData& Map = Link->GetMap();
	if (Map.bReceived && Map.Version != BuiltMapVersion)
	{
		BuildFromMap();
	}

	if (BuiltMapVersion > 0)
	{
		const FTerrainGrid& T = Link->GetTerrain();
		if (T.bReceived && T.Version != BuiltTerrainVersion)
		{
			BuildTerrain();
			BuildRoads();     // re-drape roads over the real terrain
			BuildZones();     // and put the load/dump zones on it
		}
		else if (!T.bReceived && !bFlatGroundBuilt && GetWorld()->GetTimeSeconds() - MapBuiltTime > 3.0)
		{
			BuildFlatGround();   // backend has no terrain message yet -> flat ground so the scene is usable
		}
	}

	if (BuiltMapVersion > 0 && Link->GetFrameCount() != LastFrame)
	{
		LastFrame = Link->GetFrameCount();
		SyncEntities();
		UpdateZoneActivity();
	}

	// Zone labels always face the camera (they were read mirrored from the far side).
	if (APlayerCameraManager* Cam = UGameplayStatics::GetPlayerCameraManager(this, 0))
	{
		const FVector CamLoc = Cam->GetCameraLocation();
		for (USceneComponent* L : ZoneLabels)
		{
			if (!L) continue;
			const FVector ToCam = CamLoc - L->GetComponentLocation();
			L->SetWorldRotation(FRotator(0.f, ToCam.Rotation().Yaw, 0.f));
		}
	}

	DrawOverlays();
}

void AMineWorld::BuildFromMap()
{
	const FMapData& Map = GetLink()->GetMap();
	Origin = FVector((Map.BoundsMin.X + Map.BoundsMax.X) * 0.5, (Map.BoundsMin.Y + Map.BoundsMax.Y) * 0.5, Map.BoundsMin.Z);
	BuiltMapVersion = Map.Version;
	BuiltTerrainVersion = 0;
	bFlatGroundBuilt = false;
	MapBuiltTime = GetWorld()->GetTimeSeconds();

	BuildRoads();
	BuildZones();
	FitCamera();
	UE_LOG(LogTemp, Log, TEXT("MineWorld: map built (origin %s)"), *Origin.ToString());
}

void AMineWorld::BuildTerrain()
{
	const FTerrainGrid& G = GetLink()->GetTerrain();
	BuiltTerrainVersion = G.Version;

	TArray<FVector> V; TArray<int32> Tri; TArray<FVector> N; TArray<FVector2D> UV; TArray<FLinearColor> Col;
	V.Reserve(G.NX * G.NY); N.Reserve(G.NX * G.NY); UV.Reserve(G.NX * G.NY); Col.Reserve(G.NX * G.NY);

	float MinH = TNumericLimits<float>::Max(), MaxH = TNumericLimits<float>::Lowest();
	for (float H : G.Heights) { MinH = FMath::Min(MinH, H); MaxH = FMath::Max(MaxH, H); }
	const float Range = FMath::Max(1.f, MaxH - MinH);

	auto P = [&](int32 I, int32 J) { return SimToWorld(FVector(G.X0 + I * G.DX, G.Y0 + J * G.DY, G.At(I, J))); };

	for (int32 J = 0; J < G.NY; ++J)
	{
		for (int32 I = 0; I < G.NX; ++I)
		{
			const FVector Pos = P(I, J);
			V.Add(Pos);
			FVector Nrm = FVector::CrossProduct(P(I + 1, J) - P(I - 1, J), P(I, J + 1) - P(I, J - 1)).GetSafeNormal();
			if (Nrm.Z < 0) Nrm = -Nrm;
			N.Add(Nrm.IsNearlyZero() ? FVector::UpVector : Nrm);
			UV.Add(FVector2D(Pos.X, Pos.Y) / 2000.0);
			const float A = (G.At(I, J) - MinH) / Range;
			const float Slope = 1.f - FMath::Abs(Nrm.Z);   // 0 flat .. 1 vertical
			Col.Add(MineGroundColor(A, Slope * 2.5f, Pos.X, Pos.Y));
		}
	}
	for (int32 J = 0; J < G.NY - 1; ++J)
	{
		for (int32 I = 0; I < G.NX - 1; ++I)
		{
			const int32 A = J * G.NX + I;
			AddQuad(Tri, A, A + 1, A + G.NX, A + G.NX + 1);
		}
	}

	GroundMesh->ClearAllMeshSections();
	GroundMesh->CreateMeshSection_LinearColor(0, V, Tri, N, UV, Col, TArray<FProcMeshTangent>(), true);
	if (GroundMaterial) GroundMesh->SetMaterial(0, GroundMaterial);
	bFlatGroundBuilt = false;
	UE_LOG(LogTemp, Log, TEXT("MineWorld: terrain built %dx%d, height %.1f..%.1f m"), G.NX, G.NY, MinH, MaxH);
}

void AMineWorld::BuildFlatGround()
{
	const FMapData& Map = GetLink()->GetMap();
	const FVector Pad(100.0, 100.0, 0.0);
	const FVector A = SimToWorld(FVector(Map.BoundsMin.X, Map.BoundsMin.Y, Map.BoundsMin.Z) - Pad);
	const FVector B = SimToWorld(FVector(Map.BoundsMax.X, Map.BoundsMax.Y, Map.BoundsMin.Z) + Pad);
	const float Z = A.Z - 50.f;

	TArray<FVector> V = { FVector(A.X, A.Y, Z), FVector(B.X, A.Y, Z), FVector(A.X, B.Y, Z), FVector(B.X, B.Y, Z) };
	TArray<int32> Tri; AddQuad(Tri, 0, 1, 2, 3);
	TArray<FVector> N = { FVector::UpVector, FVector::UpVector, FVector::UpVector, FVector::UpVector };
	TArray<FVector2D> UV = { FVector2D(0, 0), FVector2D(1, 0), FVector2D(0, 1), FVector2D(1, 1) };
	const FLinearColor C(0.35f, 0.28f, 0.2f);
	TArray<FLinearColor> Col = { C, C, C, C };

	GroundMesh->ClearAllMeshSections();
	GroundMesh->CreateMeshSection_LinearColor(0, V, Tri, N, UV, Col, TArray<FProcMeshTangent>(), true);
	if (GroundMaterial) GroundMesh->SetMaterial(0, GroundMaterial);
	bFlatGroundBuilt = true;
	UE_LOG(LogTemp, Warning, TEXT("MineWorld: no terrain message received - using flat ground"));
}

void AMineWorld::BuildRoads()
{
	const FMapData& Map = GetLink()->GetMap();
	const FTerrainGrid& G = GetLink()->GetTerrain();
	const float Half = RoadWidthM * 0.5f;

	TArray<FVector> V; TArray<int32> Tri; TArray<FVector> N; TArray<FVector2D> UV; TArray<FLinearColor> Col;
	// Haul roads are compacted grey-brown gravel with darker wheel ruts and a rock berm on each side.
	const FLinearColor Gravel(0.26f, 0.23f, 0.20f);
	const FLinearColor Rut(0.14f, 0.12f, 0.11f);
	const FLinearColor Berm(0.33f, 0.28f, 0.22f);
	const float BermW = 2.0f, BermH = 1.2f;
	// Across the road, left to right: berm foot, berm top, road edge, rut, centre, rut, road edge, berm top, berm foot.
	const float Off[9]  = { Half + BermW * 1.6f, Half + BermW * 0.5f, Half, Half * 0.45f, 0.f, -Half * 0.45f, -Half, -(Half + BermW * 0.5f), -(Half + BermW * 1.6f) };
	const float Lift[9] = { -0.3f, BermH, 0.f, 0.f, 0.f, 0.f, 0.f, BermH, -0.3f };
	const FLinearColor Cols[9] = { Berm, Berm, Gravel, Rut, Gravel, Rut, Gravel, Berm, Berm };
	constexpr int32 W = 9;

	for (const FRoadPolyline& Road : Map.Roads)
	{
		const TArray<FVector>& Pts = Road.Points;
		const int32 Count = Pts.Num();
		if (Count < 2) continue;
		const int32 Base = V.Num();

		for (int32 i = 0; i < Count; ++i)
		{
			const FVector Prev = Pts[FMath::Max(0, i - 1)];
			const FVector Next = Pts[FMath::Min(Count - 1, i + 1)];
			FVector Dir = FVector(Next.X - Prev.X, Next.Y - Prev.Y, 0.0).GetSafeNormal();
			if (Dir.IsNearlyZero()) Dir = FVector::ForwardVector;
			const FVector Side(-Dir.Y, Dir.X, 0.0);

			FVector C = Pts[i];
			float GroundZ;
			if (G.Sample(C.X, C.Y, GroundZ)) C.Z = FMath::Max(C.Z, GroundZ);
			C.Z += RoadLiftM;

			for (int32 k = 0; k < W; ++k)
			{
				FVector P = C + Side * Off[k];
				P.Z += Lift[k];
				V.Add(SimToWorld(P));
				N.Add(FVector::UpVector);
				UV.Add(FVector2D(float(k) / (W - 1), i));
				Col.Add(Cols[k] * (0.92f + 0.16f * Hash2(i, k + Base)));
			}
		}
		for (int32 i = 0; i < Count - 1; ++i)
		{
			for (int32 k = 0; k < W - 1; ++k)
			{
				const int32 A = Base + i * W + k;
				AddQuad(Tri, A, A + 1, A + W, A + W + 1);
			}
		}
	}

	RoadMesh->ClearAllMeshSections();
	if (V.Num() > 0)
	{
		RoadMesh->CreateMeshSection_LinearColor(0, V, Tri, N, UV, Col, TArray<FProcMeshTangent>(), false);
		if (GroundMaterial) RoadMesh->SetMaterial(0, GroundMaterial);
	}
	UE_LOG(LogTemp, Log, TEXT("MineWorld: %d roads -> %d vertices"), Map.Roads.Num(), V.Num());
}

void AMineWorld::BuildZones()
{
	const FMapData& Map = GetLink()->GetMap();
	const FTerrainGrid& Terrain = GetLink()->GetTerrain();
	LoadZoneMarkers->ClearInstances();
	ZoneCentres.Reset();
	DumpZoneMarkers->ClearInstances();
	for (USceneComponent* L : ZoneLabels) { if (L) L->DestroyComponent(); }
	ZoneLabels.Reset();

	auto AddZone = [&](const FString& NodeId, UInstancedStaticMeshComponent* ISM, const FColor& TextColor, const TCHAR* Prefix)
	{
		const FVector* P = Map.Nodes.Find(NodeId);
		if (!P) return;
		// Sit the zone ON the terrain surface, like trucks and roads do. The raw node height is
		// the pit floor from the map file, but the sim's terrain is a smoothed surface, so deep
		// pit nodes ended up floating under the ground.
		FVector SimP = *P;
		float GroundZ = 0.f;
		if (Terrain.bReceived && Terrain.Sample(SimP.X, SimP.Y, GroundZ)) SimP.Z = GroundZ;
		const FVector W = SimToWorld(SimP);
		ISM->AddInstance(FTransform(FRotator::ZeroRotator, W + FVector(0, 0, 60), FVector(35.f, 35.f, 1.f)), true);   // 35 m disc
		ZoneCentres.Add(NodeId, W);
		if (bShowMachines) PlaceZoneProp(NodeId, W, ISM == LoadZoneMarkers);

		UTextRenderComponent* T = NewObject<UTextRenderComponent>(this);
		T->SetupAttachment(Root);
		T->RegisterComponent();
		T->SetWorldLocation(W + FVector(0, 0, 2500));
		T->SetHorizontalAlignment(EHTA_Center);
		T->SetWorldSize(700.f);
		T->SetTextRenderColor(TextColor);
		// "load_zone_15" -> "LOAD 15" (the full id is still in the truck panel)
		FString Short = NodeId;
		int32 Us = INDEX_NONE;
		if (NodeId.FindLastChar(TEXT('_'), Us)) Short = NodeId.Mid(Us + 1);
		T->SetText(FText::FromString(FString::Printf(TEXT("%s %s"), Prefix, *Short)));
		ZoneLabels.Add(T);
	};

	for (const FString& Z : Map.LoadZones) AddZone(Z, LoadZoneMarkers, FColor(80, 255, 80), TEXT("LOAD"));
	for (const FString& Z : Map.DumpZones) AddZone(Z, DumpZoneMarkers, FColor(120, 160, 255), TEXT("DUMP"));
}

void AMineWorld::FitCamera() const
{
	if (AMineCameraPawn* Pawn = Cast<AMineCameraPawn>(UGameplayStatics::GetPlayerPawn(this, 0)))
	{
		Pawn->SetActorLocation(FVector::ZeroVector);
		Pawn->SetZoom(GetMapExtentWorld() * 0.9f);
	}
}

// ─────────────────────────────────────────────────────────────────────────────
//  Entities
// ─────────────────────────────────────────────────────────────────────────────
// Status light / coal heap at the edge of the zone disc, on the outer side (pit wall), facing the zone centre.
void AMineWorld::PlaceZoneProp(const FString& NodeId, const FVector& ZoneWorld, bool bLoadZone)
{
	FVector Out = FVector(ZoneWorld.X, ZoneWorld.Y, 0.0).GetSafeNormal();
	if (Out.IsNearlyZero()) Out = FVector::ForwardVector;
	FVector P = ZoneWorld + Out * (bLoadZone ? 1900.f : 2400.f);
	const FVector Sim = WorldToSim(P);
	float GroundZ;
	if (GetLink()->GetTerrain().Sample(Sim.X, Sim.Y, GroundZ)) P.Z = SimToWorld(FVector(Sim.X, Sim.Y, GroundZ)).Z;
	const FRotator Facing(0.f, (-Out).Rotation().Yaw, 0.f);

	FActorSpawnParameters Params;
	Params.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
	AActor* Prop = nullptr;
	if (bLoadZone)
	{
		TObjectPtr<AMineZoneLight>* Found = ZoneLights.Find(NodeId);
		Prop = (Found && IsValid(*Found)) ? Found->Get() : nullptr;
		if (!Prop) { Prop = GetWorld()->SpawnActor<AMineZoneLight>(AMineZoneLight::StaticClass(), FTransform::Identity, Params); ZoneLights.Add(NodeId, Cast<AMineZoneLight>(Prop)); }
	}
	else
	{
		TObjectPtr<AMineStockpile>* Found = Stockpiles.Find(NodeId);
		Prop = (Found && IsValid(*Found)) ? Found->Get() : nullptr;
		if (!Prop) { Prop = GetWorld()->SpawnActor<AMineStockpile>(AMineStockpile::StaticClass(), FTransform::Identity, Params); Stockpiles.Add(NodeId, Cast<AMineStockpile>(Prop)); }
		if (AMineStockpile* Pile = Cast<AMineStockpile>(Prop)) Pile->SetDumpCount(DumpCounts.FindRef(NodeId));
	}
	if (Prop)
	{
		Prop->SetActorLocationAndRotation(P, Facing);
		Prop->SetActorScale3D(FVector(bLoadZone ? EntityScale : 1.f));
	}
}

// Zone light pulses amber while an empty truck is stopped at its zone; a pile grows when a truck empties near it.
void AMineWorld::UpdateZoneActivity()
{
	const float NearCm = 3000.f;
	for (const auto& Pair : TruckActors)
	{
		const AMineTruck* Truck = Pair.Value.Get();
		if (!IsValid(Truck)) continue;
		const bool bLoaded = Truck->State.bLoaded;
		const bool* Was = TruckWasLoaded.Find(Pair.Key);
		if (Was && *Was && !bLoaded)
		{
			// Dump event -> nearest dump zone within 60 m.
			FString Best; double BestD = 6000.0 * 6000.0;
			for (const auto& Z : Stockpiles)
			{
				const FVector* C = ZoneCentres.Find(Z.Key);
				if (!C) continue;
				const double D = FVector::DistSquared2D(*C, Truck->GetActorLocation());
				if (D < BestD) { BestD = D; Best = Z.Key; }
			}
			if (!Best.IsEmpty())
			{
				const int32 N = ++DumpCounts.FindOrAdd(Best);
				if (AMineStockpile* Pile = Stockpiles.FindRef(Best).Get()) Pile->SetDumpCount(N);
			}
		}
		TruckWasLoaded.Add(Pair.Key, bLoaded);
	}

	for (const auto& Ex : ZoneLights)
	{
		AMineZoneLight* Machine = Ex.Value.Get();
		const FVector* C = ZoneCentres.Find(Ex.Key);
		if (!IsValid(Machine) || !C) continue;
		bool bBusy = false;
		for (const auto& Pair : TruckActors)
		{
			const AMineTruck* Truck = Pair.Value.Get();
			if (IsValid(Truck) && !Truck->State.bLoaded && Truck->State.SpeedKmh < 3.f &&
				FVector::DistSquared2D(*C, Truck->GetActorLocation()) < NearCm * NearCm) { bBusy = true; break; }
		}
		Machine->SetWorking(bBusy);
	}
}

void AMineWorld::SetEntityScale(float NewScale)
{
	EntityScale = FMath::Clamp(NewScale, 0.1f, 10.f);
	for (const auto& Pair : TruckActors) { if (IsValid(Pair.Value)) Pair.Value->SetBaseScale(EntityScale); }
	for (const auto& Pair : TowerActors) { if (IsValid(Pair.Value)) Pair.Value->SetBaseScale(EntityScale); }
	for (const auto& Pair : ZoneLights) { if (IsValid(Pair.Value)) Pair.Value->SetActorScale3D(FVector(EntityScale)); }
}

void AMineWorld::SyncEntities()
{
	USimLinkSubsystem* Link = GetLink();
	FActorSpawnParameters Params;
	Params.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;

	TSet<int32> SeenTrucks;
	for (const FTruckState& T : Link->GetTrucks())
	{
		SeenTrucks.Add(T.Id);
		TObjectPtr<AMineTruck>* Found = TruckActors.Find(T.Id);
		AMineTruck* Actor = Found ? Found->Get() : nullptr;
		const bool bNew = !IsValid(Actor);
		if (bNew)
		{
			Actor = GetWorld()->SpawnActor<AMineTruck>(TruckClass ? TruckClass.Get() : AMineTruck::StaticClass(), FTransform::Identity, Params);
			if (!Actor) continue;
			Actor->SetActorScale3D(FVector(EntityScale));
			TruckActors.Add(T.Id, Actor);
		}
		Actor->ApplyState(T);
		const FVector Loc = SimToWorld(T.Position);
		const float Yaw = SimYawToWorld(T.AngleRad);
		float Pitch = 0.f, Roll = 0.f;
		GroundTilt(Loc, Yaw, Pitch, Roll);
		Actor->SetTarget(Loc, Yaw, bNew, Pitch, Roll);
	}
	for (auto It = TruckActors.CreateIterator(); It; ++It)
	{
		if (!SeenTrucks.Contains(It.Key())) { if (IsValid(It.Value())) It.Value()->Destroy(); It.RemoveCurrent(); }
	}

	TSet<FString> SeenTowers;
	for (const FTowerState& T : Link->GetTowers())
	{
		SeenTowers.Add(T.Id);
		TObjectPtr<AMineTower>* Found = TowerActors.Find(T.Id);
		AMineTower* Actor = Found ? Found->Get() : nullptr;
		const bool bNew = !IsValid(Actor);
		if (bNew)
		{
			Actor = GetWorld()->SpawnActor<AMineTower>(TowerClass ? TowerClass.Get() : AMineTower::StaticClass(), FTransform::Identity, Params);
			if (!Actor) continue;
			Actor->SetActorScale3D(FVector(EntityScale));
			TowerActors.Add(T.Id, Actor);
		}
		Actor->ApplyState(T);
		Actor->SetTarget(SimToWorld(T.Position), 0.f, bNew);
	}
	for (auto It = TowerActors.CreateIterator(); It; ++It)
	{
		if (!SeenTowers.Contains(It.Key())) { if (IsValid(It.Value())) It.Value()->Destroy(); It.RemoveCurrent(); }
	}
}

void AMineWorld::DrawOverlays() const
{
	UWorld* W = GetWorld();
	if (!W) return;
	const USimLinkSubsystem* Link = GetLink();

	// Attachment points follow the entity scale (truck cab top, tower radio head).
	auto TruckTop = [](const AActor* A) { return A->GetActorLocation() + FVector(0, 0, 550.f * A->GetActorScale3D().Z); };
	auto TowerHead = [](const AActor* A) { return A->GetActorLocation() + FVector(0, 0, 2750.f * A->GetActorScale3D().Z); };

	if (bShowLinks)
	{
		// truck -> connected tower (from telemetry "connected_tower")
		for (const auto& Pair : TruckActors)
		{
			const AMineTruck* Truck = Pair.Value.Get();
			if (!IsValid(Truck) || Truck->State.ConnectedTower.IsEmpty()) continue;
			const AMineTower* Tower = FindTowerActor(Truck->State.ConnectedTower);
			if (!IsValid(Tower)) continue;
			DrawDebugLine(W, TruckTop(Truck), TowerHead(Tower), FColor(0, 200, 255), false, -1.f, 0, 25.f);
		}
	}
	if (bShowCommRadius)
	{
		for (const auto& Pair : TowerActors)
		{
			const AMineTower* Tower = Pair.Value.Get();
			if (!IsValid(Tower) || Tower->State.CommRadiusM <= 0.f) continue;
			const FColor C = Tower->State.bActive ? FColor(0, 255, 120) : FColor(120, 120, 120);
			DrawDebugCircle(W, Tower->GetActorLocation() + FVector(0, 0, 200), Tower->State.CommRadiusM * WorldScale, 96, C,
				false, -1.f, 0, 40.f, FVector(1, 0, 0), FVector(0, 1, 0), false);
		}
	}

	// Selected entity: where is it going? Line to its destination + a beacon on the node.
	if (!Link) return;
	auto DrawDestination = [&](const AActor* From, const FVector& FromPoint, const FString& NodeId, const FColor& C)
	{
		const FVector* Sim = Link->GetMap().Nodes.Find(NodeId);
		if (!Sim) return;
		FVector SimDest = *Sim;
		float GroundZ = 0.f;
		if (Link->GetTerrain().bReceived && Link->GetTerrain().Sample(SimDest.X, SimDest.Y, GroundZ)) SimDest.Z = GroundZ;
		const FVector Dest = SimToWorld(SimDest);
		const float S = From->GetActorScale3D().Z;
		DrawDebugLine(W, FromPoint, Dest + FVector(0, 0, 300.f * S), C, false, -1.f, 0, 30.f);
		DrawDebugLine(W, Dest, Dest + FVector(0, 0, 4000.f * S), C, false, -1.f, 0, 60.f);
		DrawDebugCircle(W, Dest + FVector(0, 0, 100), 1500.f * S, 48, C, false, -1.f, 0, 40.f, FVector(1, 0, 0), FVector(0, 1, 0), false);
	};
	for (const auto& Pair : TruckActors)
	{
		const AMineTruck* Truck = Pair.Value.Get();
		if (IsValid(Truck) && Truck->IsSelected() && !Truck->State.TargetNode.IsEmpty())
			DrawDestination(Truck, TruckTop(Truck), Truck->State.TargetNode, FColor(255, 200, 0));
	}
	for (const auto& Pair : TowerActors)
	{
		const AMineTower* Tower = Pair.Value.Get();
		if (IsValid(Tower) && Tower->IsSelected() && !Tower->State.TargetNode.IsEmpty() && Tower->State.TargetNode != Tower->State.CurrentNode)
			DrawDestination(Tower, TowerHead(Tower), Tower->State.TargetNode, FColor(255, 120, 255));
	}
}

// ─────────────────────────────────────────────────────────────────────────────
//  Queries
// ─────────────────────────────────────────────────────────────────────────────
bool AMineWorld::FindNearestNode(const FVector& WorldPos, bool bZonesOnly, FString& OutNodeId) const
{
	const USimLinkSubsystem* Link = GetLink();
	if (!Link || !Link->GetMap().bReceived) return false;
	const FMapData& Map = Link->GetMap();

	double Best = TNumericLimits<double>::Max();
	for (const auto& Pair : Map.Nodes)
	{
		if (bZonesOnly && !Map.LoadZones.Contains(Pair.Key) && !Map.DumpZones.Contains(Pair.Key)) continue;
		const double D = FVector::DistSquared2D(SimToWorld(Pair.Value), WorldPos);
		if (D < Best) { Best = D; OutNodeId = Pair.Key; }
	}
	return Best < TNumericLimits<double>::Max();
}

AMineTruck* AMineWorld::FindTruckActor(int32 TruckId) const
{
	const TObjectPtr<AMineTruck>* F = TruckActors.Find(TruckId);
	return F ? F->Get() : nullptr;
}

AMineTower* AMineWorld::FindTowerActor(const FString& TowerId) const
{
	const TObjectPtr<AMineTower>* F = TowerActors.Find(TowerId);
	return F ? F->Get() : nullptr;
}

void AMineWorld::GetTruckIdsSorted(TArray<int32>& Out) const
{
	TruckActors.GetKeys(Out);
	Out.Sort();
}
