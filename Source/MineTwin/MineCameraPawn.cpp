// MineCameraPawn.cpp
#include "MineCameraPawn.h"

#include "GameFramework/SpringArmComponent.h"
#include "GameFramework/PlayerController.h"
#include "Camera/CameraComponent.h"
#include "InputCoreTypes.h"

AMineCameraPawn::AMineCameraPawn()
{
	PrimaryActorTick.bCanEverTick = true;

	Root = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
	SetRootComponent(Root);

	Arm = CreateDefaultSubobject<USpringArmComponent>(TEXT("Arm"));
	Arm->SetupAttachment(Root);
	Arm->bDoCollisionTest = false;
	Arm->bUsePawnControlRotation = false;
	Arm->bEnableCameraLag = true;
	Arm->CameraLagSpeed = 8.f;
	Arm->TargetArmLength = DesiredArm;
	Arm->SetRelativeRotation(FRotator(Pitch, Yaw, 0.f));

	Camera = CreateDefaultSubobject<UCameraComponent>(TEXT("Camera"));
	Camera->SetupAttachment(Arm);
	Camera->SetFieldOfView(60.f);

	bUseControllerRotationYaw = false;
	bUseControllerRotationPitch = false;
}

void AMineCameraPawn::SetZoom(float ArmLength)
{
	DesiredArm = FMath::Clamp(ArmLength, MinArm, MaxArm);
}

void AMineCameraPawn::Zoom(float Steps)
{
	SetZoom(DesiredArm * FMath::Pow(0.85f, Steps));
}

void AMineCameraPawn::Follow(AActor* Target, bool bCloseUp)
{
	FollowTarget = Target;
	if (Target && bCloseUp) SetZoom(12000.f);
}

void AMineCameraPawn::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);

	APlayerController* PC = Cast<APlayerController>(GetController());
	if (PC)
	{
		// Pan (relative to camera yaw). Any manual pan stops "follow".
		FVector2D Move(0.f, 0.f);
		if (PC->IsInputKeyDown(EKeys::W) || PC->IsInputKeyDown(EKeys::Up))    Move.X += 1.f;
		if (PC->IsInputKeyDown(EKeys::S) || PC->IsInputKeyDown(EKeys::Down))  Move.X -= 1.f;
		if (PC->IsInputKeyDown(EKeys::D) || PC->IsInputKeyDown(EKeys::Right)) Move.Y += 1.f;
		if (PC->IsInputKeyDown(EKeys::A) || PC->IsInputKeyDown(EKeys::Left))  Move.Y -= 1.f;
		if (!Move.IsNearlyZero())
		{
			FollowTarget.Reset();
			const FRotator YawRot(0.f, Yaw, 0.f);
			const FVector Fwd = YawRot.RotateVector(FVector::ForwardVector);
			const FVector Right = YawRot.RotateVector(FVector::RightVector);
			const float Speed = Arm->TargetArmLength * PanSpeedFactor;
			AddActorWorldOffset((Fwd * Move.X + Right * Move.Y).GetSafeNormal() * Speed * DeltaSeconds);
		}

		if (PC->IsInputKeyDown(EKeys::Q)) Yaw -= RotateSpeed * DeltaSeconds;
		if (PC->IsInputKeyDown(EKeys::E)) Yaw += RotateSpeed * DeltaSeconds;

		// Right-mouse drag orbits.
		if (PC->IsInputKeyDown(EKeys::RightMouseButton))
		{
			float DX = 0.f, DY = 0.f;
			PC->GetInputMouseDelta(DX, DY);
			Yaw += DX * 2.f;
			Pitch = FMath::Clamp(Pitch + DY * 2.f, -88.f, -10.f);
		}
	}

	if (FollowTarget.IsValid())
	{
		SetActorLocation(FMath::VInterpTo(GetActorLocation(), FollowTarget->GetActorLocation(), DeltaSeconds, 4.f));
	}

	Arm->SetRelativeRotation(FRotator(Pitch, Yaw, 0.f));
	Arm->TargetArmLength = FMath::FInterpTo(Arm->TargetArmLength, DesiredArm, DeltaSeconds, 6.f);
}
