// Loriini, inside Archicad.
//
// Two jobs, and they are separate on purpose.
//
// The first is the commands, in three groups, every one of them a thing
// Archicad's C++ API can do and its JSON API never exposed:
//
//   Commands.hpp          the 3D projection and 3D Documents
//   DrawingCommands.hpp   fills, with the attributes that make them right
//   ProjectCommands.hpp   where the tool is standing, and what it can see
//   TeamworkCommands.hpp  what a Teamwork project lets it write, and taking it
//
// The test for belonging here is narrow and worth restating: no JSON command
// exists for it anywhere, in Tapir or in Archicad's own API.
//
// Tapir's own commands are built in beside them (Tapir/, registered by
// InstallTapirCommands), so Loriini is the only add-on a workstation needs.
// They keep Tapir's code and schemas unchanged and answer under a namespace of
// their own, "LoriiniTapir"; see Tapir/README.md.
//
// The second is the interface: a menu and a palette, so Loriini is a thing in
// Archicad rather than a window a colleague has to go and find in the Start
// menu. That matters more than it sounds: a tool nobody can see from inside
// the project they are working on is a tool that gets used once. Neither runs
// the study itself -- the analysis lives in Python, where it is tested -- they
// start the app and get out of the way.
//
// The palette shows all seven studies at once as pictures rather than as a
// hidden list of words. It is not, as this said until 17 September 2026, the
// only surface that can show a drawing -- a menu item carries an icon in its
// own string, which Tapir does; see LoriiniPalette.hpp.

#include "Commands.hpp"
#include "ApiCompat.hpp"
#include "DrawingCommands.hpp"
#include "ProjectCommands.hpp"
#include "ModelCommands.hpp"
#include "LayoutCommands.hpp"
#include "IfcCommands.hpp"
#include "TeamworkCommands.hpp"

// Tapir's commands, built in. By relative path on purpose; see the header.
#include "../Tapir/TapirCommands.hpp"

#include "Launch.hpp"
#include "LoriiniPalette.hpp"
#include "ResourceIds.hpp"

#include "APIEnvir.h"
#include "ACAPinc.h"

#include <functional>

// RSGetIndString. The dev kit example reaches it through its own
// APICommon.h, which is example scaffolding rather than part of the kit.
#include "RS.hpp"


// -----------------------------------------------------------------------------
// MenuCommandHandler
// -----------------------------------------------------------------------------

GSErrCode MenuCommandHandler (const API_MenuParams* menuParams)
{
	// The resource is the question, not the item index: each menu here holds
	// exactly one item, because that is the only shape Archicad dispatches
	// correctly. See ResourceIds.hpp for what happens when it does not.
	switch (menuParams->menuItemRef.menuResID) {
		case ID_ADDON_MENU:
			Loriini::StartTheApp (GS::EmptyUniString);
			break;

		case ID_PALETTE_MENU:
			// A toggle. Asked of HasInstance first so that choosing it when no
			// palette has ever been opened does not build one in order to hide
			// it.
			if (LoriiniPalette::HasInstance () && LoriiniPalette::Instance ().IsVisible ()) {
				LoriiniPalette::Instance ().Hide ();
			} else {
				LoriiniPalette::Instance ().Show ();
			}
			break;

		default:
			break;
	}

	return NoError;
}


// -----------------------------------------------------------------------------
// Dependency definitions
// -----------------------------------------------------------------------------

API_AddonType CheckEnvironment (API_EnvirParams* envir)
{
	RSGetIndString (&envir->addOnInfo.name,        ID_ADDON_INFO, ID_ADDON_INFO_NAME, ACAPI_GetOwnResModule ());
	RSGetIndString (&envir->addOnInfo.description, ID_ADDON_INFO, ID_ADDON_INFO_DESC, ACAPI_GetOwnResModule ());

	// Preload, not Normal. The commands have to answer the moment a request
	// arrives over the JSON port, including before anybody has touched the
	// menu, and a normally-loaded add-on is not in memory until something
	// asks for it.
	return APIAddon_Preload;
}


// -----------------------------------------------------------------------------
// Interface definitions
// -----------------------------------------------------------------------------

GSErrCode RegisterInterface (void)
{
	// Two resources, one item each. They share a name line, so Archicad puts
	// both items under the one "Loriini" submenu -- which is how Tapir gets ten
	// items into one menu.
	GSErrCode err = Loriini::Api::RegisterMenu (ID_ADDON_MENU, 0, MenuCode_UserDef,
										 MenuFlag_SeparatorBefore);
	if (err != NoError) {
		return err;
	}

	return Loriini::Api::RegisterMenu (ID_PALETTE_MENU, 0, MenuCode_UserDef,
								MenuFlag_Default);
}


// -----------------------------------------------------------------------------
// Initialize
// -----------------------------------------------------------------------------

GSErrCode Initialize (void)
{
	GSErrCode err = Loriini::Api::InstallMenuHandler (ID_ADDON_MENU, MenuCommandHandler);
	if (err != NoError) {
		return err;
	}

	err = Loriini::Api::InstallMenuHandler (ID_PALETTE_MENU, MenuCommandHandler);
	if (err != NoError) {
		return err;
	}

	// Tells Archicad this add-on owns a modeless window. Without it the
	// palette opens and then disappears the first time the view changes.
	err = LoriiniPalette::RegisterPaletteControlCallBack ();
	if (err != NoError) {
		return err;
	}

	// Every command is checked. A handler that failed to install is a command
	// that answers "not found" over the wire, which reads on the Python side
	// as an add-on that is too old rather than one that is half loaded.
	//
	// Listed rather than called one at a time, because the list is now long
	// enough that a forgotten `if (err != NoError)` after one of them would
	// be invisible -- and a half-installed add-on is the failure that reads
	// as a version problem and sends somebody to the wrong place.
	const std::function<GSErrCode ()> installers[] = {
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::GetProjectionCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::SetProjectionCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::CreateDocumentFrom3DCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::SetDocumentFrom3DCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::CreateFillsCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::CreateTextsCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::PlaceFiguresCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::PlaceDrawingsCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::CreateMeshCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::CreateSlabsCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::GetCurrentDatabaseCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::SetCurrentDatabaseCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::CreateWorksheetCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::ActivateLayerCombinationCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::ModifyLayersCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::RenameAttributesCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::RenameDatabaseCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::GetGraphicOverrideCombinationsCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::GetPlaceCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::GetRenovationFiltersCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::SetRenovationFilterCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::SetViewDesignOptionsCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::SetProjectDataCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::GetProjectDataCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::GetDrawingsCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::ArrangeDrawingsCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::SetDrawingTitlePenCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::GetDrawingPrimitivesCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::Set3DFilterCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::ExportModelCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::GetIfcPropertiesCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::SetIfcPropertiesCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::GetIfcTranslatorsCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::ExportIfcCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::GetTeamworkStatusCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::ReserveTeamworkCommand> ()); },
		[] { return Loriini::Api::InstallAddOnCommandHandler (GS::NewOwned<Loriini::ReleaseTeamworkCommand> ()); },
	};

	for (const std::function<GSErrCode ()>& install : installers) {
		err = install ();
		if (err != NoError) {
			return err;
		}
	}

	// Then every command Tapir has, under the "LoriiniTapir" namespace, so
	// that the study needs this one add-on and nothing beside it. After
	// Loriini's own on purpose: if Tapir's set ever fails to register, the
	// commands only this add-on has are already answering.
	return InstallTapirCommands ();
}


// -----------------------------------------------------------------------------
// FreeData
// -----------------------------------------------------------------------------

GSErrCode FreeData (void)
{
	return NoError;
}
