// MineEntity.cpp
#include "MineEntity.h"

#include "Components/StaticMeshComponent.h"
#include "Components/TextRenderComponent.h"
#include "Components/BoxComponent.h"
#include "Engine/StaticMesh.h"
#include "Materials/MaterialInterface.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "UObject/ConstructorHelpers.h"
#include "Kismet/GameplayStatics.h"
#include "Camera/PlayerCameraManager.h"
#include "DrawDebugHelpers.h"

namespace MineAssets
{
	// Engine basic shapes — always present, no imports needed.
	static const TCHAR* Cube     = TEXT("/Engine/BasicShapes/Cube.Cube");
	static const TCHAR* Cylinder = TEXT("/Engine/BasicShapes/Cylinder.Cylinder");
	static const TCHAR* Sphere   = TEXT("/Engine/BasicShapes/Sphere.Sphere");
	// BasicShapeMaterial has a vector parameter called "Color".
	static const TCHAR* ShapeMat = TEXT("/Engine/BasicShapes/BasicShapeMaterial.BasicShapeMaterial");
}

// ─────────────────────────────────────────────────────────────────────────────
//  AMineEntity
// ─────────────────────────────────────────────────────────────────────────────
AMineEntity::AMineEntity()
{
	PrimaryActorTick.bCanEverTick = true;

	Root = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
	SetRootComponent(Root);

	// Generous invisible box so small trucks are easy to click from far away.
	ClickBox = CreateDefaultSubobject<UBoxComponent>(TEXT("ClickBox"));
	ClickBox->SetupAttachment(Root);
	ClickBox->SetCollisionEnabled(ECollisionEnabled::QueryOnly);
	ClickBox->SetCollisionResponseToAllChannels(ECR_Ignore);
	ClickBox->SetCollisionResponseToChannel(ECC_Visibility, ECR_Block);
	ClickBox->SetHiddenInGame(true);

	Body = CreateDefaultSubobject<UStaticMeshComponent>(TEXT("Body"));
	Body->SetupAttachment(Root);
	Body->SetCollisionEnabled(ECollisionEnabled::NoCollision);

	Accent = CreateDefaultSubobject<UStaticMeshComponent>(TEXT("Accent"));
	Accent->SetupAttachment(Root);
	Accent->SetCollisionEnabled(ECollisionEnabled::NoCollision);

	Label = CreateDefaultSubobject<UTextRenderComponent>(TEXT("Label"));
	Label->SetupAttachment(Root);
	Label->SetHorizontalAlignment(EHTA_Center);
	Label->SetVerticalAlignment(EVRTA_TextBottom);
	Label->SetWorldSize(300.f);
	Label->SetTextRenderColor(FColor::White);

	ModelMesh = CreateDefaultSubobject<UStaticMeshComponent>(TEXT("ModelMesh"));
	ModelMesh->SetupAttachment(Root);
	ModelMesh->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	ModelMesh->SetVisibility(false);

	static ConstructorHelpers::FObjectFinder<UMaterialInterface> MatFinder(MineAssets::ShapeMat);
	if (MatFinder.Succeeded())
	{
		Body->SetMaterial(0, MatFinder.Object);
		Accent->SetMaterial(0, MatFinder.Object);
	}
}

void AMineEntity::BeginPlay()
{
	Super::BeginPlay();
	BodyMID = Body->CreateDynamicMaterialInstance(0);
	AccentMID = Accent->CreateDynamicMaterialInstance(0);
	Label->SetRelativeLocation(FVector(0.f, 0.f, LabelHeight));

	PartMIDs.Reset();
	for (int32 i = 0; i < Parts.Num(); ++i)
	{
		UMaterialInstanceDynamic* MID = Parts[i] ? Parts[i]->CreateDynamicMaterialInstance(0) : nullptr;
		if (MID && PartColors.IsValidIndex(i)) MID->SetVectorParameterValue(TEXT("Color"), PartColors[i]);
		PartMIDs.Add(MID);
	}

	bUsingModel = TryLoadModel();
}

bool AMineEntity::TryLoadModel()
{
	if (ModelMeshPath.IsEmpty()) return false;
	UStaticMesh* Mesh = LoadObject<UStaticMesh>(nullptr, *ModelMeshPath, nullptr, LOAD_NoWarn | LOAD_Quiet);
	if (!Mesh) return false;

	ModelMesh->SetStaticMesh(Mesh);
	const FRotator Yaw(0.f, ModelYawOffset, 0.f);
	ModelMesh->SetRelativeRotation(Yaw);

	// Fit: trucks by horizontal length, towers by height. Then sit the model on the ground, centred.
	const FBox B = Mesh->GetBoundingBox();
	const FVector Size = B.GetSize();
	const float Ref = (Kind == EMineEntityKind::Tower) ? Size.Z : FMath::Max(Size.X, Size.Y);
	const float S = ModelFitSize / FMath::Max(1.f, Ref);
	ModelMesh->SetRelativeScale3D(FVector(S));
	const FVector C = B.GetCenter();
	ModelMesh->SetRelativeLocation(Yaw.RotateVector(FVector(-C.X, -C.Y, 0.f) * S) + FVector(0.f, 0.f, -B.Min.Z * S));
	ModelMesh->SetVisibility(true);

	UE_LOG(LogTemp, Log, TEXT("MineEntity: using model %s (fit x%.3f)"), *ModelMeshPath, S);
	OnModelLoaded(Size.Z * S);
	return true;
}

UStaticMeshComponent* AMineEntity::AddPart(const FName Name, UStaticMesh* Mesh, const FVector& Loc, const FVector& Scale, const FLinearColor& Color, const FRotator& Rot)
{
	UStaticMeshComponent* Part = CreateDefaultSubobject<UStaticMeshComponent>(Name);
	Part->SetupAttachment(Root);
	Part->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	Part->SetCastShadow(false);
	if (Mesh) Part->SetStaticMesh(Mesh);
	if (UMaterialInterface* Mat = Body->GetMaterial(0)) Part->SetMaterial(0, Mat);
	Part->SetRelativeLocation(Loc);
	Part->SetRelativeRotation(Rot);
	Part->SetRelativeScale3D(Scale);
	Parts.Add(Part);
	PartColors.Add(Color);
	return Part;
}

void AMineEntity::SetPartColor(int32 PartIndex, const FLinearColor& Color)
{
	if (PartColors.IsValidIndex(PartIndex)) PartColors[PartIndex] = Color;
	if (PartMIDs.IsValidIndex(PartIndex) && PartMIDs[PartIndex]) PartMIDs[PartIndex]->SetVectorParameterValue(TEXT("Color"), Color);
}

void AMineEntity::SetPartsVisible(int32 FirstIndex, int32 Count, bool bVisible)
{
	for (int32 i = FirstIndex; i < FirstIndex + Count; ++i)
	{
		if (Parts.IsValidIndex(i) && Parts[i]) Parts[i]->SetVisibility(bVisible);
	}
}

void AMineEntity::SetTarget(const FVector& WorldLocation, float YawDeg, bool bSnap, float PitchDeg, float RollDeg)
{
	const double Now = GetWorld() ? GetWorld()->GetTimeSeconds() : 0.0;
	const double Dt = Now - TargetTime;
	// Velocity from consecutive frames; ignore teleports and long gaps (pause, reconnect).
	if (bHasTarget && !bSnap && Dt > 0.005 && Dt < 0.5)
	{
		const FVector V = (WorldLocation - TargetLocation) / Dt;
		Velocity = (V.Size() < 5000.f) ? FMath::Lerp(Velocity, V, 0.5f) : FVector::ZeroVector;   // < 180 km/h
	}
	else
	{
		Velocity = FVector::ZeroVector;
	}
	TargetLocation = WorldLocation;
	TargetYaw = YawDeg;
	TargetPitch = PitchDeg;
	TargetRoll = RollDeg;
	TargetTime = Now;
	if (bSnap || !bHasTarget)
	{
		SetActorLocationAndRotation(TargetLocation, FRotator(TargetPitch, TargetYaw, TargetRoll));
	}
	bHasTarget = true;
}

void AMineEntity::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);

	// Smooth between 30 Hz telemetry frames so motion looks continuous at any frame rate.
	if (bHasTarget)
	{
		const float Ahead = FMath::Clamp(float(GetWorld()->GetTimeSeconds() - TargetTime), 0.f, MaxPredictSeconds);
		const FVector Goal = TargetLocation + Velocity * Ahead;
		const FVector NewLoc = FMath::VInterpTo(GetActorLocation(), Goal, DeltaSeconds, PositionInterpSpeed);
		const FRotator NewRot = FMath::RInterpTo(GetActorRotation(), FRotator(TargetPitch, TargetYaw, TargetRoll), DeltaSeconds, RotationInterpSpeed);
		SetActorLocationAndRotation(NewLoc, NewRot);
	}

	if (APlayerCameraManager* Cam = UGameplayStatics::GetPlayerCameraManager(this, 0))
	{
		// Billboard the label towards the camera.
		const FVector ToCam = Cam->GetCameraLocation() - Label->GetComponentLocation();
		Label->SetWorldRotation(FRotator(0.f, ToCam.Rotation().Yaw, 0.f));

		// Grow with camera distance so the entity never shrinks to a dot in map view.
		if (BaseScale < 0.f) BaseScale = GetActorScale3D().X;
		const float Dist = FVector::Dist(Cam->GetCameraLocation(), GetActorLocation());
		const float Auto = FMath::Clamp(Dist / FMath::Max(1.f, AutoScaleDistance), 1.f, MaxAutoScale);
		SetActorScale3D(FVector(BaseScale * Auto));
	}

	if (bSelected)
	{
		// Pulsing ground ring + a thin box so the selection reads at any zoom.
		const FBox Box = ClickBox->Bounds.GetBox();
		const float Pulse = 1.f + 0.12f * FMath::Sin(GetWorld()->GetTimeSeconds() * 5.f);
		const float Radius = FMath::Max(Box.GetExtent().X, Box.GetExtent().Y) * 1.3f * Pulse;
		DrawDebugCircle(GetWorld(), GetActorLocation() + FVector(0, 0, 60.f), Radius, 48, FColor::Yellow, false, -1.f, 0, 40.f,
			FVector(1, 0, 0), FVector(0, 1, 0), false);
		DrawDebugBox(GetWorld(), Box.GetCenter(), Box.GetExtent() * 1.05f, FQuat::Identity, FColor(255, 220, 0), false, -1.f, 0, 8.f);
	}
}

void AMineEntity::SetSelected(bool bInSelected)
{
	if (bSelected == bInSelected) return;
	bSelected = bInSelected;
	Label->SetTextRenderColor(bSelected ? FColor::Yellow : FColor::White);
	OnSelectionChanged(bSelected);
}

void AMineEntity::SetBodyColor(const FLinearColor& BodyColor, const FLinearColor& AccentColor)
{
	if (BodyMID) BodyMID->SetVectorParameterValue(TEXT("Color"), BodyColor);
	if (AccentMID) AccentMID->SetVectorParameterValue(TEXT("Color"), AccentColor);
}

void AMineEntity::SetLabel(const FString& Text)
{
	Label->SetText(FText::FromString(Text));
}

// ─────────────────────────────────────────────────────────────────────────────
//  AMineTruck — placeholder haul truck built from cubes; cab marks +X (forward)
// ─────────────────────────────────────────────────────────────────────────────
AMineTruck::AMineTruck()
{
	Kind = EMineEntityKind::Truck;

	static ConstructorHelpers::FObjectFinder<UStaticMesh> CubeFinder(MineAssets::Cube);
	static ConstructorHelpers::FObjectFinder<UStaticMesh> CylFinder(MineAssets::Cylinder);
	UStaticMesh* CubeMesh = CubeFinder.Succeeded() ? CubeFinder.Object : nullptr;
	UStaticMesh* CylMesh = CylFinder.Succeeded() ? CylFinder.Object : nullptr;

	// Haul truck, ~13 m long, front = +X. Engine cube is 100 cm, cylinder is 100 cm tall.
	Body->SetStaticMesh(CubeMesh);                                   // dump bed (colour = load state)
	Body->SetRelativeLocation(FVector(-180.f, 0.f, 360.f));
	Body->SetRelativeScale3D(FVector(8.4f, 5.6f, 2.6f));
	Accent->SetStaticMesh(CubeMesh);                                 // cab (colour = radio link)
	Accent->SetRelativeLocation(FVector(430.f, 0.f, 380.f));
	Accent->SetRelativeScale3D(FVector(2.6f, 5.f, 3.2f));

	const FLinearColor Chassis(0.06f, 0.06f, 0.07f);
	const FLinearColor Tyre(0.015f, 0.015f, 0.015f);
	AddPart(TEXT("Chassis"), CubeMesh, FVector(40.f, 0.f, 170.f), FVector(12.4f, 4.2f, 1.f), Chassis);
	const FRotator WheelRot(0.f, 0.f, 90.f);                         // cylinder axis -> sideways
	AddPart(TEXT("WheelFL"), CylMesh, FVector( 420.f,  270.f, 130.f), FVector(2.6f, 2.6f, 1.2f), Tyre, WheelRot);
	AddPart(TEXT("WheelFR"), CylMesh, FVector( 420.f, -270.f, 130.f), FVector(2.6f, 2.6f, 1.2f), Tyre, WheelRot);
	AddPart(TEXT("WheelRL"), CylMesh, FVector(-330.f,  270.f, 130.f), FVector(2.6f, 2.6f, 1.2f), Tyre, WheelRot);
	AddPart(TEXT("WheelRR"), CylMesh, FVector(-330.f, -270.f, 130.f), FVector(2.6f, 2.6f, 1.2f), Tyre, WheelRot);
	AddPart(TEXT("Coal"), CubeMesh, FVector(-180.f, 0.f, 510.f), FVector(7.6f, 4.8f, 0.8f), FLinearColor(0.02f, 0.02f, 0.02f));   // part 5, shown when loaded

	// Detail parts (6+): what makes a block read as a mining haul truck.
	const FLinearColor Yellow(1.f, 0.72f, 0.04f);
	const FLinearColor Steel(0.18f, 0.18f, 0.2f);
	const FLinearColor Glass(0.05f, 0.12f, 0.18f);
	AddPart(TEXT("Canopy"),   CubeMesh, FVector(330.f, 0.f, 570.f),  FVector(4.6f, 5.8f, 0.3f), Yellow);                         // 6 bed canopy over the cab
	AddPart(TEXT("Tailgate"), CubeMesh, FVector(-610.f, 0.f, 430.f), FVector(1.6f, 5.6f, 0.3f), Yellow, FRotator(-35.f, 0.f, 0.f)); // 7 sloped tail
	AddPart(TEXT("Window"),   CubeMesh, FVector(565.f, 0.f, 420.f),  FVector(0.1f, 4.2f, 1.2f), Glass);                          // 8 windscreen
	AddPart(TEXT("Grille"),   CubeMesh, FVector(600.f, 0.f, 230.f),  FVector(0.6f, 3.4f, 1.6f), Steel);                          // 9 radiator grille
	AddPart(TEXT("Bumper"),   CubeMesh, FVector(650.f, 0.f, 120.f),  FVector(0.4f, 5.4f, 0.5f), Steel);                          // 10
	AddPart(TEXT("LightL"),   CubeMesh, FVector(640.f,  170.f, 300.f), FVector(0.1f, 0.5f, 0.3f), FLinearColor(1.f, 1.f, 0.85f)); // 11
	AddPart(TEXT("LightR"),   CubeMesh, FVector(640.f, -170.f, 300.f), FVector(0.1f, 0.5f, 0.3f), FLinearColor(1.f, 1.f, 0.85f)); // 12
	AddPart(TEXT("Exhaust"),  CylMesh,  FVector(520.f, 230.f, 560.f), FVector(0.25f, 0.25f, 1.6f), Steel);                       // 13
	AddPart(TEXT("Ladder"),   CubeMesh, FVector(600.f, 140.f, 160.f), FVector(0.3f, 0.6f, 2.0f), Steel, FRotator(20.f, 0.f, 0.f)); // 14
	AddPart(TEXT("WheelRL2"), CylMesh,  FVector(-330.f,  160.f, 130.f), FVector(2.6f, 2.6f, 0.9f), Tyre, WheelRot);              // 15 dual rear tyres
	AddPart(TEXT("WheelRR2"), CylMesh,  FVector(-330.f, -160.f, 130.f), FVector(2.6f, 2.6f, 0.9f), Tyre, WheelRot);              // 16
	AddPart(TEXT("Hoist"),    CubeMesh, FVector(-40.f, 0.f, 240.f),  FVector(0.6f, 0.6f, 1.4f), Steel, FRotator(-30.f, 0.f, 0.f)); // 17 bed hoist ram

	ClickBox->SetBoxExtent(FVector(800.f, 450.f, 400.f));
	ClickBox->SetRelativeLocation(FVector(0.f, 0.f, 350.f));
	LabelHeight = 900.f;

	ModelMeshPath = TEXT("/Game/Mine/Models/SM_HaulTruck.SM_HaulTruck");
	ModelFitSize = 1300.f;   // 13 m haul truck
}

// Real truck model: hide the blocks, keep a roof beacon (yellow / red held / blue linked) and the coal heap.
void AMineTruck::OnModelLoaded(float Top)
{
	Body->SetVisibility(false);
	SetPartsVisible(0, 5, false);                       // chassis + wheels
	SetPartsVisible(6, Parts.Num() - 6, false);         // block details
	Accent->SetStaticMesh(LoadObject<UStaticMesh>(nullptr, MineAssets::Sphere));
	Accent->SetRelativeLocation(FVector(300.f, 0.f, Top + 60.f));
	Accent->SetRelativeScale3D(FVector(1.2f));
	if (Parts.IsValidIndex(5) && Parts[5]) Parts[5]->SetRelativeLocation(FVector(-180.f, 0.f, Top * 0.8f));
	LabelHeight = Top + 400.f;
	Label->SetRelativeLocation(FVector(0.f, 0.f, LabelHeight));
}

void AMineTruck::BeginPlay()
{
	Super::BeginPlay();
	// Parts that tip with the bed: bed, coal heap, canopy, tailgate. Hinge = rear bottom of the bed.
	BedParts.Reset();
	BedParts.Add(Body.Get());
	for (int32 Idx : { 5, 6, 7 }) if (Parts.IsValidIndex(Idx) && Parts[Idx]) BedParts.Add(Parts[Idx].Get());
	BedRest.Reset();
	for (USceneComponent* P : BedParts) BedRest.Add(P->GetRelativeTransform());
}

void AMineTruck::PoseBed(float AngleDeg)
{
	const FVector Hinge(-600.f, 0.f, 230.f);
	const FQuat Q(FRotator(AngleDeg, 0.f, 0.f));
	for (int32 i = 0; i < BedParts.Num(); ++i)
	{
		if (!BedParts[i] || !BedRest.IsValidIndex(i)) continue;
		const FTransform& R = BedRest[i];
		BedParts[i]->SetRelativeLocationAndRotation(Hinge + Q.RotateVector(R.GetLocation() - Hinge), Q * R.GetRotation());
	}
}

void AMineTruck::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);
	if (DumpStart < 0.0 || bUsingModel) return;
	const float T = float(GetWorld()->GetTimeSeconds() - DumpStart) / FMath::Max(0.5f, DumpSeconds);
	if (T >= 1.f) { PoseBed(0.f); DumpStart = -1.0; return; }
	// Up in the first 35%, hold, down in the last 35%.
	const float Up = FMath::SmoothStep(0.f, 0.35f, T) * (1.f - FMath::SmoothStep(0.65f, 1.f, T));
	PoseBed(DumpAngleDeg * Up);
}

void AMineTruck::ApplyState(const FTruckState& InState)
{
	if (bSeenState && bWasLoaded && !InState.bLoaded && GetWorld()) DumpStart = GetWorld()->GetTimeSeconds();
	bWasLoaded = InState.bLoaded;
	bSeenState = true;

	State = InState;
	TruckId = InState.Id;

	FLinearColor BodyColor = FLinearColor(1.f, 0.72f, 0.04f);              // mining yellow
	if (InState.bHeld) BodyColor = FLinearColor(0.9f, 0.05f, 0.05f);       // operator hold = red
	SetPartsVisible(5, 1, InState.bLoaded);                                // coal heap on the bed
	const FLinearColor CabColor = InState.ConnectedTower.IsEmpty() ? FLinearColor(0.25f, 0.25f, 0.25f) : FLinearColor(0.1f, 0.6f, 1.f);
	if (bUsingModel) SetBodyColor(BodyColor, InState.bHeld ? BodyColor : (InState.ConnectedTower.IsEmpty() ? FLinearColor(1.f, 0.72f, 0.04f) : CabColor));
	else SetBodyColor(BodyColor, CabColor);

	SetLabel(FString::Printf(TEXT("T%d  %.0f km/h%s"), InState.Id, InState.SpeedKmh, InState.bHeld ? TEXT("  HELD") : TEXT("")));
}

// ─────────────────────────────────────────────────────────────────────────────
//  AMineTower — mast + head; colour shows battery
// ─────────────────────────────────────────────────────────────────────────────
AMineTower::AMineTower()
{
	Kind = EMineEntityKind::Tower;

	static ConstructorHelpers::FObjectFinder<UStaticMesh> CubeFinder(MineAssets::Cube);
	static ConstructorHelpers::FObjectFinder<UStaticMesh> CylFinder(MineAssets::Cylinder);
	static ConstructorHelpers::FObjectFinder<UStaticMesh> SphereFinder(MineAssets::Sphere);
	UStaticMesh* CubeMesh = CubeFinder.Succeeded() ? CubeFinder.Object : nullptr;
	UStaticMesh* CylMesh = CylFinder.Succeeded() ? CylFinder.Object : nullptr;
	UStaticMesh* SphereMesh = SphereFinder.Succeeded() ? SphereFinder.Object : nullptr;

	// Mobile comm tower on a tracked base: base, 25 m mast, radio head (colour = battery), antenna.
	Body->SetStaticMesh(CylMesh);                                     // mast
	Body->SetRelativeLocation(FVector(0.f, 0.f, 1450.f));
	Body->SetRelativeScale3D(FVector(0.9f, 0.9f, 25.f));
	Accent->SetStaticMesh(SphereMesh);                                // radio head
	Accent->SetRelativeLocation(FVector(0.f, 0.f, 2750.f));
	Accent->SetRelativeScale3D(FVector(3.2f, 3.2f, 3.2f));

	AddPart(TEXT("Base"), CubeMesh, FVector(0.f, 0.f, 120.f), FVector(6.f, 4.5f, 2.4f), FLinearColor(0.12f, 0.12f, 0.13f));          // 0
	AddPart(TEXT("Antenna"), CylMesh, FVector(0.f, 0.f, 3250.f), FVector(0.2f, 0.2f, 7.f), FLinearColor(0.9f, 0.9f, 0.9f));         // 1
	AddPart(TEXT("BattBack"), CubeMesh, FVector(0.f, 420.f, 1250.f), FVector(0.7f, 0.3f, 20.f), FLinearColor(0.03f, 0.03f, 0.03f)); // 2
	AddPart(TEXT("BattFill"), CubeMesh, FVector(0.f, 440.f, 1250.f), FVector(0.6f, 0.3f, 20.f), FLinearColor(0.1f, 0.9f, 0.2f));   // 3
	BatteryBarIndex = 3;

	// Detail parts (4+): mobile tower on a skid trailer with solar panels, outriggers, guy wires and dish antennas.
	const FLinearColor Steel(0.35f, 0.36f, 0.38f);
	const FLinearColor Dark(0.08f, 0.08f, 0.09f);
	const FLinearColor Orange(0.95f, 0.4f, 0.05f);
	const FLinearColor Solar(0.04f, 0.07f, 0.2f);
	AddPart(TEXT("Trailer"),  CubeMesh, FVector(0.f, 0.f, 290.f),  FVector(7.5f, 3.2f, 1.0f), Orange);                               // 4
	AddPart(TEXT("Panel1"),   CubeMesh, FVector(-200.f, 0.f, 470.f), FVector(3.0f, 3.6f, 0.08f), Solar, FRotator(0.f, 0.f, 25.f)); // 5
	AddPart(TEXT("Panel2"),   CubeMesh, FVector( 200.f, 0.f, 470.f), FVector(3.0f, 3.6f, 0.08f), Solar, FRotator(0.f, 0.f, 25.f)); // 6
	AddPart(TEXT("OutA"),     CubeMesh, FVector(0.f, 0.f, 60.f),   FVector(11.f, 0.3f, 0.3f), Dark, FRotator(0.f, 45.f, 0.f));       // 7 outriggers
	AddPart(TEXT("OutB"),     CubeMesh, FVector(0.f, 0.f, 60.f),   FVector(11.f, 0.3f, 0.3f), Dark, FRotator(0.f, -45.f, 0.f));      // 8
	AddPart(TEXT("Guy1"),     CylMesh,  FVector( 500.f, 0.f, 1300.f), FVector(0.04f, 0.04f, 27.9f), Steel, FRotator(21.f, 0.f, 0.f)); // 9 guy wires
	AddPart(TEXT("Guy2"),     CylMesh,  FVector(-500.f, 0.f, 1300.f), FVector(0.04f, 0.04f, 27.9f), Steel, FRotator(21.f, 180.f, 0.f)); // 10
	AddPart(TEXT("Guy3"),     CylMesh,  FVector(0.f,  500.f, 1300.f), FVector(0.04f, 0.04f, 27.9f), Steel, FRotator(21.f, 90.f, 0.f)); // 11
	AddPart(TEXT("Guy4"),     CylMesh,  FVector(0.f, -500.f, 1300.f), FVector(0.04f, 0.04f, 27.9f), Steel, FRotator(21.f, -90.f, 0.f)); // 12
	AddPart(TEXT("Dish1"),    CylMesh,  FVector( 150.f, 0.f, 2450.f), FVector(1.4f, 1.4f, 0.15f), FLinearColor(0.9f, 0.9f, 0.9f), FRotator(90.f, 0.f, 0.f)); // 13
	AddPart(TEXT("Dish2"),    CylMesh,  FVector(-150.f, 0.f, 2300.f), FVector(1.4f, 1.4f, 0.15f), FLinearColor(0.9f, 0.9f, 0.9f), FRotator(90.f, 180.f, 0.f)); // 14
	AddPart(TEXT("Beacon"),   SphereMesh, FVector(0.f, 0.f, 3620.f), FVector(0.5f), FLinearColor(1.f, 0.1f, 0.05f));                 // 15 aircraft warning light

	ClickBox->SetBoxExtent(FVector(500.f, 500.f, 1700.f));
	ClickBox->SetRelativeLocation(FVector(0.f, 0.f, 1700.f));
	LabelHeight = 3800.f;

	ModelMeshPath = TEXT("/Game/Mine/Models/SM_CommTower.SM_CommTower");
	ModelFitSize = 3000.f;   // 30 m mast
}

// Real tower model: hide mast, base and antenna; keep the battery-coloured head sphere and the battery bar.
void AMineTower::OnModelLoaded(float Top)
{
	Body->SetVisibility(false);
	SetPartsVisible(0, 2, false);
	SetPartsVisible(4, Parts.Num() - 4, false);
	Accent->SetRelativeLocation(FVector(0.f, 0.f, FMath::Min(Top, 2750.f)));
	Accent->SetRelativeScale3D(FVector(2.f));
}

void AMineTower::ApplyState(const FTowerState& InState)
{
	State = InState;
	TowerId = InState.Id;

	const float B = FMath::Clamp(InState.BatteryPct / 100.f, 0.f, 1.f);
	FLinearColor Head = FLinearColor::LerpUsingHSV(FLinearColor(1.f, 0.f, 0.f), FLinearColor(0.f, 1.f, 0.1f), B);
	if (!InState.bActive) Head = FLinearColor(0.3f, 0.3f, 0.3f);
	if (!InState.bAlive)  Head = FLinearColor(0.02f, 0.02f, 0.02f);
	SetBodyColor(FLinearColor(0.8f, 0.8f, 0.85f), Head);

	// Battery bar beside the mast: 20 m tall at 100 %, anchored at 2.5 m.
	if (Parts.IsValidIndex(BatteryBarIndex) && Parts[BatteryBarIndex])
	{
		const float H = 20.f * FMath::Max(B, 0.01f);
		Parts[BatteryBarIndex]->SetRelativeScale3D(FVector(0.6f, 0.3f, H));
		Parts[BatteryBarIndex]->SetRelativeLocation(FVector(0.f, 440.f, 250.f + H * 50.f));
		SetPartColor(BatteryBarIndex, Head);
	}

	SetLabel(FString::Printf(TEXT("%s  %.0f%%%s"), *InState.Id, InState.BatteryPct,
		!InState.bActive ? TEXT("  OFF") : (InState.bMoving ? TEXT("  moving") : TEXT(""))));
}
