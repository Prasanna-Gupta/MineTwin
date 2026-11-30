// MineGameMode.cpp
#include "MineGameMode.h"

#include "MineWorld.h"
#include "MineCameraPawn.h"
#include "MinePlayerController.h"
#include "MineHUD.h"
#include "EngineUtils.h"
#include "Engine/World.h"

AMineGameMode::AMineGameMode()
{
	DefaultPawnClass = AMineCameraPawn::StaticClass();
	PlayerControllerClass = AMinePlayerController::StaticClass();
	HUDClass = AMineHUD::StaticClass();
	MineWorldClass = AMineWorld::StaticClass();
}

void AMineGameMode::StartPlay()
{
	Super::StartPlay();

	// If nobody placed a MineWorld in the level, spawn one, so "press Play" always works.
	TActorIterator<AMineWorld> It(GetWorld());
	if (!It)
	{
		UClass* Cls = MineWorldClass ? MineWorldClass.Get() : AMineWorld::StaticClass();
		GetWorld()->SpawnActor<AMineWorld>(Cls, FTransform::Identity);
	}
}
