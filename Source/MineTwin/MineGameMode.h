// MineGameMode.h — wires the camera pawn, controller and HUD, and makes sure a MineWorld exists.
#pragma once

#include "CoreMinimal.h"
#include "GameFramework/GameModeBase.h"
#include "MineGameMode.generated.h"

class AMineWorld;

UCLASS()
class MINETWIN_API AMineGameMode : public AGameModeBase
{
	GENERATED_BODY()
public:
	AMineGameMode();
	virtual void StartPlay() override;

	// Set to a BP child of AMineWorld if you want custom materials/meshes (Day 6-7).
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine") TSubclassOf<AMineWorld> MineWorldClass;
};
