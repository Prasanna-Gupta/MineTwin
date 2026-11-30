// MineProps.cpp
#include "MineProps.h"

#include "Components/StaticMeshComponent.h"
#include "Engine/StaticMesh.h"
#include "Materials/MaterialInterface.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "UObject/ConstructorHelpers.h"

// ─────────────────────────────────────────────────────────────────────────────
AMinePropBase::AMinePropBase()
{
	PrimaryActorTick.bCanEverTick = true;
	Root = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
	SetRootComponent(Root);

	static ConstructorHelpers::FObjectFinder<UStaticMesh> CubeF(TEXT("/Engine/BasicShapes/Cube.Cube"));
	static ConstructorHelpers::FObjectFinder<UStaticMesh> CylF(TEXT("/Engine/BasicShapes/Cylinder.Cylinder"));
	static ConstructorHelpers::FObjectFinder<UStaticMesh> ConeF(TEXT("/Engine/BasicShapes/Cone.Cone"));
	CubeMesh = CubeF.Succeeded() ? CubeF.Object : nullptr;
	CylMesh = CylF.Succeeded() ? CylF.Object : nullptr;
	ConeMesh = ConeF.Succeeded() ? ConeF.Object : nullptr;
}

UStaticMeshComponent* AMinePropBase::AddShape(USceneComponent* Parent, const FName Name, UStaticMesh* Mesh, const FVector& Loc, const FVector& Scale, const FLinearColor& Color, const FRotator& Rot)
{
	static ConstructorHelpers::FObjectFinder<UMaterialInterface> MatF(TEXT("/Engine/BasicShapes/BasicShapeMaterial.BasicShapeMaterial"));
	UStaticMeshComponent* S = CreateDefaultSubobject<UStaticMeshComponent>(Name);
	S->SetupAttachment(Parent ? Parent : Root.Get());
	S->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	if (Mesh) S->SetStaticMesh(Mesh);
	if (MatF.Succeeded()) S->SetMaterial(0, MatF.Object);
	S->SetRelativeLocation(Loc);
	S->SetRelativeRotation(Rot);
	S->SetRelativeScale3D(Scale);
	Shapes.Add(S);
	ShapeColors.Add(Color);
	return S;
}

void AMinePropBase::BeginPlay()
{
	Super::BeginPlay();
	for (int32 i = 0; i < Shapes.Num(); ++i)
	{
		if (UMaterialInstanceDynamic* M = Shapes[i] ? Shapes[i]->CreateDynamicMaterialInstance(0) : nullptr)
		{
			M->SetVectorParameterValue(TEXT("Color"), ShapeColors[i]);
		}
	}
}

// ─────────────────────────────────────────────────────────────────────────────
//  Zone status light
// ─────────────────────────────────────────────────────────────────────────────
AMineZoneLight::AMineZoneLight()
{
	AddShape(Root, TEXT("Foot"), CubeMesh, FVector(0.f, 0.f, 15.f), FVector(0.8f, 0.8f, 0.3f), FLinearColor(0.15f, 0.15f, 0.16f));
	AddShape(Root, TEXT("Post"), CylMesh,  FVector(0.f, 0.f, 200.f), FVector(0.12f, 0.12f, 3.8f), FLinearColor(0.35f, 0.35f, 0.37f));
	AddShape(Root, TEXT("Lamp"), CylMesh,  FVector(0.f, 0.f, 420.f), FVector(0.45f, 0.45f, 0.5f), FLinearColor(0.1f, 0.5f, 0.15f));   // index 2
	AddShape(Root, TEXT("Cap"),  CubeMesh, FVector(0.f, 0.f, 452.f), FVector(0.55f, 0.55f, 0.08f), FLinearColor(0.1f, 0.1f, 0.1f));
}

void AMineZoneLight::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);
	if (!LampMID && Shapes.IsValidIndex(2) && Shapes[2]) LampMID = Cast<UMaterialInstanceDynamic>(Shapes[2]->GetMaterial(0));
	if (!LampMID) return;
	Blend = FMath::FInterpTo(Blend, bWorking ? 1.f : 0.f, DeltaSeconds, 3.f);
	const float Pulse = 0.55f + 0.45f * FMath::Sin(GetWorld()->GetTimeSeconds() * 4.f);
	const FLinearColor Idle(0.1f, 0.5f, 0.15f);
	const FLinearColor Busy = FLinearColor(1.f, 0.6f, 0.05f) * (0.6f + 0.8f * Pulse);
	LampMID->SetVectorParameterValue(TEXT("Color"), FMath::Lerp(Idle, Busy, Blend));
}

// ─────────────────────────────────────────────────────────────────────────────
//  Stockpile
// ─────────────────────────────────────────────────────────────────────────────
AMineStockpile::AMineStockpile()
{
	// Engine cone: 100 cm base diameter, 100 cm tall, pivot at its centre.
	Pile = AddShape(Root, TEXT("Pile"), ConeMesh, FVector(0.f, 0.f, 50.f), FVector(1.f), FLinearColor(0.035f, 0.032f, 0.03f));
	SetDumpCount(0);
	Pile->SetRelativeScale3D(TargetScale);
	Pile->SetRelativeLocation(FVector(0.f, 0.f, TargetScale.Z * 50.f));
}

void AMineStockpile::SetDumpCount(int32 Count)
{
	// Starts as a 6 m wide low heap and grows slowly towards MaxRadiusM.
	const float Radius = FMath::Min(3.f + 0.8f * FMath::Sqrt(float(Count)), MaxRadiusM);   // m
	const float Height = Radius * 0.3f;   // low, flat heap
	TargetScale = FVector(Radius * 2.f, Radius * 2.f, Height);
}

void AMineStockpile::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);
	if (!Pile) return;
	const FVector S = FMath::VInterpTo(Pile->GetRelativeScale3D(), TargetScale, DeltaSeconds, 1.f);
	Pile->SetRelativeScale3D(S);
	Pile->SetRelativeLocation(FVector(0.f, 0.f, S.Z * 50.f));
}
