#include "ModelCommands.hpp"
#include "ApiCompat.hpp"

#include "Triangulate.hpp"

#include <cmath>
#include <cstdio>
#include <cstring>
#include <vector>

namespace Loriini {

namespace {

// The format's first eight bytes and its version, matching
// `ingest/native.py`. Both sides carry them so a mismatched add-on and tool
// say so instead of reading one layout as another.
const char* const MAGIC = "LORIINIM";
const UInt32 FORMAT_VERSION = 3;

// The same, with each triangle's surface transparency after its corners:
// written only when the caller asks for it, so a tool from before it was
// added never meets a file it would refuse.
const UInt32 FORMAT_VERSION_WITH_TRANSPARENCY = 4;

// As `Projection.cpp` has it: the kit offers no constant and a literal at the
// point of use is a literal somebody has to count the digits of.
const double PI = 3.14159265358979323846;


// A file written a field at a time, little-endian, as the reader expects.
//
// Buffered in memory and written once at the end: a large project is tens of
// megabytes and tens of thousands of small `fwrite` calls are most of the
// cost. Tens of megabytes is also small enough that holding it is not a
// question -- the IFC this replaces was 692 MB on the same project.
class Writer {
public:
	void Bytes (const void* data, size_t length)
	{
		const char* at = static_cast<const char*> (data);
		buffer.insert (buffer.end (), at, at + length);
	}

	void U32 (UInt32 value)			{ Bytes (&value, sizeof (value)); }
	void I32 (Int32 value)			{ Bytes (&value, sizeof (value)); }
	void F64 (double value)			{ Bytes (&value, sizeof (value)); }
	void F32 (float value)			{ Bytes (&value, sizeof (value)); }

	// Length-prefixed UTF-8, because a name can carry anything a person typed
	// and a null terminator is not a length.
	void Text (const GS::UniString& value)
	{
		// `auto` because the type `ToCStr` returns is private to
		// `GS::UniString`, and CC_UTF8 because the default is the system code
		// page -- a layer named with anything outside it would arrive here as
		// mojibake, and layer names are what every selection is made on.
		const auto utf8 = value.ToCStr (CC_UTF8);
		const char* bytes = utf8.Get ();
		const UInt32 length = static_cast<UInt32> (strlen (bytes));
		U32 (length);
		Bytes (bytes, length);
	}

	bool Save (const GS::UniString& path) const
	{
		FILE* file = Open (path);
		if (file == nullptr) {
			return false;
		}
		const size_t written = buffer.empty ()
			? 0
			: fwrite (buffer.data (), 1, buffer.size (), file);
		fclose (file);
		return written == buffer.size ();
	}

	size_t Size () const			{ return buffer.size (); }

private:
	std::vector<char> buffer;

	// The file, opened for writing by its name as the platform spells one.
	//
	// Windows spells a path in UTF-16, and that is the name it is opened by.
	// It was opened by its narrow name in the system code page, `ToCStr`'s
	// default, and a path the code page cannot spell -- the temporary folder
	// of a user whose name is Czech or Greek on a Western European Windows --
	// became a path that does not exist: every export failed with "Could not
	// write the model file", on that computer and no other. The wide buffer
	// is held in a named local for the reason `Launch.cpp` gives: `ToUStr`
	// lends it out from a helper that owns it.
	//
	// A Mac spells every path in UTF-8, and has no `fopen_s` at all: it is
	// from C11's optional Annex K, which Microsoft's library carries and
	// Apple's does not.
	static FILE* Open (const GS::UniString& path)
	{
#if defined (WINDOWS)
		const auto wide = path.ToUStr ();
		FILE* file = nullptr;
		return _wfopen_s (&file, reinterpret_cast<const wchar_t*> (wide.Get ()), L"wb") == 0
			? file
			: nullptr;
#else
		return std::fopen (path.ToCStr (CC_UTF8).Get (), "wb");
#endif
	}
};


// The name of the layer an element sits on, or "" where it cannot be read.
//
// Cached, because a project has a hundred and fifty layers and tens of
// thousands of elements, and asking the attribute manager once per element is
// the difference between seconds and minutes.
class LayerNames {
public:
	GS::UniString Of (API_AttributeIndex index)
	{
		const Int32 key = Api::AttributeIndexToInt (index);
		const auto found = known.find (key);
		if (found != known.end ()) {
			return found->second;
		}

		API_Attribute attribute = {};
		attribute.header.typeID = API_LayerID;
		attribute.header.index = index;
		GS::UniString name;
		if (ACAPI_Attribute_Get (&attribute) == NoError) {
			name = GS::UniString (attribute.header.name);
		}
		known[key] = name;
		return name;
	}

private:
	// By number: from 27 an index is a class with no ordering to key a map on.
	std::map<Int32, GS::UniString> known;
};


// Storey names by index, read once. The analysis needs the name rather than
// the index: a storey is named the same on every project that has one and
// indexed differently on each.
std::map<short, GS::UniString> StoreyNames ()
{
	std::map<short, GS::UniString> names;
	API_StoryInfo info = {};
	if (Api::GetStorySettings (&info) != NoError || info.data == nullptr) {
		return names;
	}
	const short first = info.firstStory;
	const short last = info.lastStory;
	for (short index = first; index <= last; ++index) {
		const API_StoryType& storey = (*info.data)[index - first];
		names[storey.index] = GS::UniString (storey.uName);
	}
	BMKillHandle (reinterpret_cast<GSHandle*> (&info.data));
	return names;
}


// The IFC class the analysis expects for this element type.
//
// Only the distinctions the analysis actually makes. Everything that is not a
// space occludes, and the scene builder treats every occluder alike, so a
// coarse mapping here costs nothing and a fine one would be a second table to
// keep in step with Archicad's element list.
GS::UniString IfcClassOf (const API_ElemType& elemType)
{
	switch (elemType.typeID) {
		case API_ZoneID:		return "IfcSpace";
		case API_WallID:		return "IfcWall";
		case API_SlabID:		return "IfcSlab";
		case API_RoofID:		return "IfcRoof";
		case API_ColumnID:		return "IfcColumn";
		case API_BeamID:		return "IfcBeam";
		case API_MeshID:		return "IfcGeographicElement";
		case API_WindowID:		return "IfcWindow";
		case API_DoorID:		return "IfcDoor";
		case API_ShellID:		return "IfcShell";
		case API_MorphID:		return "IfcBuildingElementProxy";
		case API_CurtainWallID:	return "IfcCurtainWall";
		case API_ObjectID:		return "IfcBuildingElementProxy";
		default:				return "IfcBuildingElementProxy";
	}
}


// Zones shown in the 3D model for the length of one export, then put back.
//
// A Zone is what a communal-open-space study *measures*, and on a real project
// it is almost always switched off in "Filter Elements in 3D" -- nobody wants
// zone solids in a rendering. So the first live export carried 17,640 elements
// and not one space, and the study had nothing to measure.
//
// The alternative was to ask each office to tick the box, which is the same
// "configure every machine by hand" that sent the IFC route to the wall
// (D103). So the filter is set here, the model is regenerated, and the
// previous setting is restored whichever way the command leaves.
//
// The struct is read, modified and written rather than built, for the reason
// D98 gives: it also carries the storey filter, the marquee and the cut
// planes, and a command that composed it from nothing would throw away
// somebody's settings without mentioning it. `convert` is the kit's "must
// convert" flag -- without it the setting changes and the model goes on
// showing what it already converted, which reads exactly like doing nothing.
class ZonesInTheModel {
public:
	explicit ZonesInTheModel (GSErrCode& err)
	{
		err = Api::Get3DImageSets (&settings);
		if (err != NoError) {
			return;
		}
		const auto found = settings.elemTypeFilter.find (API_ZoneID);
		wasShown = found != settings.elemTypeFilter.end () ? found->second : false;

		// Written back **whether or not anything needed changing**, and that is
		// the point rather than a detail.
		//
		// The kit's "must convert" flag is the only way from here to make
		// Archicad rebuild the 3D model, and the model has to be rebuilt
		// because the caller has just changed which layers are visible. An
		// earlier version skipped the write when the filter already showed
		// Zones, and then walked whatever had been converted when somebody
		// opened the 3D window -- minutes earlier, under different layers.
		//
		// Measured on Silverwater, 17 September 2026: `export_state` switched
		// `07 | Fills.Areas` on and Archicad confirmed it, the filter already
		// showed every element type so nothing was written, and the export
		// carried 22 of the project's 159 layers and not one element from that
		// layer. The layer change was real and simply arrived after the
		// conversion it was meant to affect.
		API_3DFilterAndCutSettings wanted = settings;
		wanted.elemTypeFilter[API_ZoneID] = true;
		bool convert = true;
		err = Api::Change3DImageSets (&wanted, &convert);
		// Only a filter this *changed* has to be put back. The rebuild itself
		// leaves nothing to restore.
		changed = err == NoError && !wasShown;
	}

	~ZonesInTheModel ()
	{
		if (!changed) {
			return;
		}
		bool convert = true;
		Api::Change3DImageSets (&settings, &convert);
	}

	bool WasAlreadyShown () const		{ return wasShown; }

private:
	API_3DFilterAndCutSettings settings = {};
	bool wasShown = false;
	bool changed = false;
};


// The window that was in front, put back in front when the export is done.
//
// The export has to bring the 3D window forward to build the model, and
// leaving it there is not harmless: with the 3D window in front, Archicad 26
// refuses every save through the API as APIERR_READONLY. Measured on Kogarah,
// 30 September 2026: SaveProject succeeded with a floor plan in front, failed
// read-only straight after an export, and succeeded again once a floor plan
// was clicked -- and a study saves to read its sheets back, so every run lost
// its tables at the last step.
//
// Declared before `ZonesInTheModel` so it is destroyed after it: the filter
// goes back while the 3D window is still in front, then the window follows.
class WindowPutBack {
public:
	WindowPutBack ()
	{
		known = Api::GetCurrentWindow (&before) == NoError;
	}

	~WindowPutBack ()
	{
		if (known && before.typeID != APIWind_3DModelID) {
			Api::ChangeWindow (&before);
		}
	}

private:
	API_WindowInfo before = {};
	bool known = false;
};


// The renovation filter the 3D window shows, for the length of one export,
// and the one it had put back after (D228).
//
// A massing kept under a renovation filter -- demolished, existing, new --
// is in or out of the model by the filter the 3D window shows, and that is
// whatever somebody last picked there. A study asked to read the model under
// the planned state has to set it rather than trust it. Set with the 3D
// window in front: a renovation filter belongs to a window, and the floor
// plan's is not the 3D window's.
//
// Not tried in Archicad when written (9 December 2026): the call is the
// kit's own, the one SetRenovationFilter makes on the floor plan.
class RenovationFilterShown {
public:
	RenovationFilterShown (const API_Guid& wanted, GS::UniString& name, GSErrCode& err)
	{
		GS::Array<API_Guid> guids;
		err = Api::GetRenovationFilters (&guids);
		if (err != NoError) {
			return;
		}
		bool known = false;
		for (const API_Guid& guid : guids) {
			if (guid == wanted) {
				known = true;
				break;
			}
		}
		if (!known) {
			err = APIERR_BADPARS;
			return;
		}
		if (Api::GetRenovationFilterName (&wanted, &name) != NoError) {
			name = APIGuidToString (wanted);
		}
		hadOne = Api::GetActualRenovationFilter (&before) == NoError;
		if (hadOne && before == wanted) {
			hadOne = false;		// already shown: nothing to put back
			return;
		}
		err = Api::SetActualRenovationFilter (&wanted);
	}

	~RenovationFilterShown ()
	{
		if (hadOne) {
			Api::SetActualRenovationFilter (&before);
		}
	}

private:
	API_Guid before = APINULLGuid;
	bool hadOne = false;
};


// A Zone's own name, which is not its element ID and is what a study selects on.
//
// Archicad keeps two strings on a Zone and they are easy to mistake for each
// other. On Silverwater's communal open space the element ID is
// "Communal Open Space" and the *name* is "NON RESIDENTIAL" -- and it is the
// name that `--zone-name` matches. Archicad's own IFC export writes the ID
// into `Name` and the name into `LongName`, and `scene._named_one_of` checks
// both for exactly that reason, so this file carries both and keeps the same
// mapping.
//
// Empty for anything that is not a Zone. Only Zones have a second string, and
// inventing one for a wall would be a field nothing sets and everything has to
// read past.
GS::UniString ZoneNameOf (const API_Guid& guid, const API_ElemType& elemType)
{
	if (elemType.typeID != API_ZoneID) {
		return GS::UniString ();
	}
	API_Element element = {};
	element.header.guid = guid;
	if (ACAPI_Element_Get (&element) != NoError) {
		return GS::UniString ();
	}
	return GS::UniString (element.zone.roomName);
}


// One vertex, moved out of its body's own frame into the project's.
//
// `API_BodyType` carries a `tranmat`, and ignoring it is only harmless for the
// bodies that happen to be built in world coordinates. Walls and slabs are;
// **library parts are not**. A window or a door is a GDL object whose body is
// modelled about its own origin, so an untransformed walk puts every one of
// them within a few centimetres of z = 0 whatever storey it belongs to.
//
// Measured on Kogarah, 17 September 2026: all 106 marked living-room openings
// came out at z 0.10..0.20 m while their apartments stood at 23..43 m, so the
// nearest room was 23 m away, every opening resolved to nothing, and the study
// assessed 0 of 91 apartments. The massing and communal studies were unharmed
// and that is the tell -- they occlude with walls and slabs and never look at
// an opening.
//
// `tmx` is 3x4, row-major, the fourth column the offset -- the same layout
// `Projection.cpp` builds by hand.
API_Coord3D Placed (const API_Tranmat& tm, double x, double y, double z)
{
	API_Coord3D out = {};
	out.x = tm.tmx[0] * x + tm.tmx[1] * y + tm.tmx[2] * z + tm.tmx[3];
	out.y = tm.tmx[4] * x + tm.tmx[5] * y + tm.tmx[6] * z + tm.tmx[7];
	out.z = tm.tmx[8] * x + tm.tmx[9] * y + tm.tmx[10] * z + tm.tmx[11];
	return out;
}


// One element's triangles, gathered from every body Archicad converted for it.
struct Triangles {
	std::vector<float> xyz;			// nine floats per triangle
	std::vector<UInt8> transparency;	// one per triangle, its surface's percent

	void Add (const API_Coord3D& a, const API_Coord3D& b, const API_Coord3D& c, UInt8 seeThrough)
	{
		const API_Coord3D corners[3] = { a, b, c };
		for (const API_Coord3D& corner : corners) {
			xyz.push_back (static_cast<float> (corner.x));
			xyz.push_back (static_cast<float> (corner.y));
			xyz.push_back (static_cast<float> (corner.z));
		}
		transparency.push_back (seeThrough);
	}

	UInt32 Count () const			{ return static_cast<UInt32> (xyz.size () / 9); }
};


// A polygon's surface by number. `iumat` is a number in some kits and an
// `API_AttributeIndex` -- a class of its own from 27 -- in others, so the
// number is taken as it comes and anything else goes through the kit's own
// conversion. A template rather than a second overload, because on 26 the
// index *is* a number and the two would be one function defined twice.
inline Int32 SurfaceNumber (Int32 index)		{ return index; }
template <typename Index>
inline Int32 SurfaceNumber (const Index& index)	{ return Api::AttributeIndexToInt (index); }


// How transparent each surface of the 3D model is, in percent, read once.
//
// From the 3D model's own pool of surfaces rather than the attribute, because
// that pool is what a polygon refers to -- and it holds the surfaces a GDL
// object defines for itself, which have no attribute to look up.
class SurfaceTransparency {
public:
	UInt8 Of (Int32 index)
	{
		if (index <= 0) {
			return 0;
		}
		const auto found = known.find (index);
		if (found != known.end ()) {
			return found->second;
		}
		API_Component3D surface = {};
		surface.header.typeID = API_UmatID;
		surface.header.index = index;
		UInt8 percent = 0;
		if (Api::Get3DComponent (&surface) == NoError) {
			const short read = surface.umat.mater.transpPc;
			percent = static_cast<UInt8> (read < 0 ? 0 : (read > 100 ? 100 : read));
		}
		known[index] = percent;
		return percent;
	}

private:
	std::map<Int32, UInt8> known;
};


// Whether an element's glass is part of a building's envelope, and so is
// written as solid whatever its surface says. Sun let through a window or a
// curtain wall would shine through the building behind it -- a glazed tower
// casting a shadow of its floor slabs alone -- so the glass that is let
// through is the free-standing kind: a balustrade's panels, a screen, a
// canopy. Whether sun reaches a room through its own window is a separate
// question, and the room studies answer it with their own rule.
bool GlassIsEnvelope (const API_ElemType& elemType)
{
	switch (elemType.typeID) {
		case API_WindowID:
		case API_DoorID:
		case API_SkylightID:
		case API_CurtainWallID:
		case API_CurtainWallSegmentID:
		case API_CurtainWallFrameID:
		case API_CurtainWallPanelID:
		case API_CurtainWallJunctionID:
		case API_CurtainWallAccessoryID:
			return true;
		default:
			return false;
	}
}


// What happened to the polygons, reported with the export so a run can say
// how its faces were made rather than leave it to be inferred from a result.
struct FaceCounts {
	Int32 polygons = 0;
	Int32 withHoles = 0;			// an inner contour after a zero separator
	Int32 concave = 0;				// Archicad's own APIPgon_Concav flag
	Int32 triangulated = 0;			// by earcut, holes and concavity respected
	Int32 failed = 0;				// earcut gave nothing; the polygon is left out
	Int32 areaMismatch = 0;			// triangles and outline disagree by more than 1%
};


// One vertex of the active body, placed in the model.
bool VertexOf (const API_Tranmat& tranmat, Int32 index, Point3& out)
{
	API_Component3D vertex = {};
	vertex.header.typeID = API_VertID;
	vertex.header.index = index;
	if (Api::Get3DComponent (&vertex) != NoError) {
		return false;
	}
	const API_Coord3D placed = Placed (tranmat, vertex.vert.x, vertex.vert.y, vertex.vert.z);
	out = Point3 { placed.x, placed.y, placed.z };
	return true;
}


// Walk one body and add its polygons to `into`.
//
// `ACAPI_3D_GetComponent` is index-based and one-based, and a polygon's edges
// are reached through its edge *references* rather than directly: `fpedg` to
// `lpedg` index into the body's pedg array, each entry a signed edge index
// whose sign says which way round the edge is walked. A zero entry starts a
// new contour, which is a hole.
//
// Every contour is kept and the polygon is triangulated whole
// (`Triangulate.hpp`), because a fan from the first corner -- what this did
// first -- is exact only for a convex polygon, and a wall round a window is
// usually a concave outline. The fan covered the opening.
//
// Each triangle carries its polygon's surface transparency, or 0 where the
// element's glass is its envelope (`GlassIsEnvelope`) or nobody asked.
bool AddBody (Int32 bodyIndex, Triangles& into, FaceCounts& counts,
			  SurfaceTransparency* surfaces, bool glassIsEnvelope)
{
	API_Component3D body = {};
	body.header.typeID = API_BodyID;
	body.header.index = bodyIndex;
	if (Api::Get3DComponent (&body) != NoError) {
		return false;
	}
	const API_Tranmat tranmat = body.body.tranmat;

	std::vector<Point3> triangles;
	std::vector<UInt8> seeThrough;			// one per triangle in `triangles`
	for (Int32 p = 1; p <= body.body.nPgon; ++p) {
		API_Component3D pgon = {};
		pgon.header.typeID = API_PgonID;
		pgon.header.index = p;
		if (Api::Get3DComponent (&pgon) != NoError) {
			continue;
		}
		++counts.polygons;
		// Every triangle this polygon becomes, below, takes its surface.
		const UInt8 transparency = (surfaces == nullptr || glassIsEnvelope)
			? 0
			: surfaces->Of (SurfaceNumber (pgon.pgon.iumat));
		const size_t before = triangles.size ();
		if ((pgon.pgon.status & APIPgon_Concav) != 0) {
			++counts.concave;
		}

		std::vector<std::vector<Point3>> contours (1);
		for (Int32 e = pgon.pgon.fpedg; e <= pgon.pgon.lpedg; ++e) {
			API_Component3D pedg = {};
			pedg.header.typeID = API_PedgID;
			pedg.header.index = e;
			if (Api::Get3DComponent (&pedg) != NoError) {
				continue;
			}
			const Int32 edgeIndex = pedg.pedg.pedg;
			if (edgeIndex == 0) {
				if (!contours.back ().empty ()) {
					contours.emplace_back ();
				}
				continue;
			}

			API_Component3D edge = {};
			edge.header.typeID = API_EdgeID;
			edge.header.index = std::abs (edgeIndex);
			if (Api::Get3DComponent (&edge) != NoError) {
				continue;
			}
			Point3 point = {};
			if (VertexOf (tranmat, edgeIndex > 0 ? edge.edge.vert1 : edge.edge.vert2, point)) {
				contours.back ().push_back (point);
			}
		}
		while (contours.size () > 1 && contours.back ().size () < 3) {
			contours.pop_back ();
		}
		if (contours.size () > 1) {
			++counts.withHoles;
		}

		// A lone triangle is already exact.
		if (contours.size () == 1 && contours[0].size () == 3) {
			triangles.insert (triangles.end (), contours[0].begin (), contours[0].end ());
		} else {
			const Triangulated made = Triangulate (contours, triangles);
			if (!made.ok) {
				++counts.failed;
				continue;
			}
			++counts.triangulated;
			if (std::fabs (made.triangleArea - made.polygonArea) > 0.01 * made.polygonArea + 1e-9) {
				++counts.areaMismatch;
			}
		}
		seeThrough.insert (seeThrough.end (), (triangles.size () - before) / 3, transparency);
	}

	for (size_t k = 0; k + 2 < triangles.size (); k += 3) {
		into.Add (API_Coord3D { triangles[k].x, triangles[k].y, triangles[k].z },
				  API_Coord3D { triangles[k + 1].x, triangles[k + 1].y, triangles[k + 1].z },
				  API_Coord3D { triangles[k + 2].x, triangles[k + 2].y, triangles[k + 2].z },
				  seeThrough[k / 3]);
	}
	return true;
}

}		// namespace


GS::String ExportModelCommand::GetName () const			{ return "ExportModel"; }

GS::Optional<GS::UniString> ExportModelCommand::GetInputParametersSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"path": {
				"type": "string",
				"description": "Where to write the model. Overwritten if it is there."
			},
			"transparency": {
				"type": "boolean",
				"description": "Write each triangle's surface transparency, in percent, as format 4 -- 0 for the glass of windows, doors, skylights and curtain walls. Default false, format 3."
			},
			"renovationFilter": {
				"type": "string",
				"description": "The guid of the renovation filter to read the model under, shown in the 3D window for the export and put back after. Left out, the 3D window's own."
			}
		},
		"required": [ "path" ],
		"additionalProperties": false
	})");
}

GS::Optional<GS::UniString> ExportModelCommand::GetResponseSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"success": { "type": "boolean" },
			"path": { "type": "string" },
			"elements": { "type": "integer" },
			"triangles": { "type": "integer" },
			"bytes": { "type": "integer" },
			"zonesWereShown": {
				"type": "boolean",
				"description": "Whether Zones were already on in the 3D filter, or switched on for this export."
			},
			"renovationFilter": {
				"type": "string",
				"description": "The name of the renovation filter the model was read under. Only with one asked for."
			},
			"transparentTriangles": {
				"type": "integer",
				"description": "Triangles written with a transparency above 0. Only with transparency asked for."
			},
			"polygons": { "type": "integer" },
			"polygonsWithHoles": { "type": "integer" },
			"polygonsConcave": { "type": "integer" },
			"triangulated": { "type": "integer" },
			"triangulationFailed": { "type": "integer" },
			"areaMismatch": { "type": "integer" },
			"error": { "type": "object" }
		},
		"additionalProperties": false
	})");
}

GS::ObjectState ExportModelCommand::Execute (const GS::ObjectState& parameters,
											 GS::ProcessControl& /*processControl*/) const
{
	GS::UniString path;
	if (!parameters.Get ("path", path) || path.IsEmpty ()) {
		return Failed ("ExportModel needs a 'path' to write to.", APIERR_BADPARS);
	}
	bool withTransparency = false;
	parameters.Get ("transparency", withTransparency);
	GS::UniString filterText;
	parameters.Get ("renovationFilter", filterText);

	// Whatever window the person had in front, back in front at the end.
	const WindowPutBack window;

	// Zones into the model before the sight is taken, because turning them on
	// regenerates it. Held for the length of the export and put back after.
	GSErrCode zonesErr = NoError;
	const ZonesInTheModel zones (zonesErr);
	if (zonesErr != NoError) {
		return Failed (
			"Could not switch Zones on in the 3D filter, so the study would have "
			"nothing to measure. Show Zones in 'Filter Elements in 3D' and run again.",
			zonesErr);
	}

	// Rebuild the 3D model, explicitly, before anything is read.
	//
	// The caller has just changed which layers are visible, and the model does
	// not follow a layer change on its own -- it holds whatever was converted
	// when somebody last generated it. Writing the 3D filter back with the
	// kit's must-convert flag rebuilds after a *filter* change and, measured on
	// Silverwater on 17 September 2026, not after a layer one: an export taken
	// straight after `export_state` switched `07 | Fills.Areas` on carried the
	// same 22 layers as before, and none of that layer's Zones.
	//
	// So the model is regenerated outright. This is the documented way to make
	// Archicad build it, and it is what a person does by opening the 3D window.
	// Failure is not fatal: a model already converted under the right layers is
	// still the right model, and the counts in the response say what was found.
	// `APIDo_ChangeWindowID` onto the 3D window, which is the documented way
	// and the one a person takes by clicking the 3D button. There is no
	// `APIDo_Show3DID` in this kit; switching *to* the window is what builds
	// the model.
	API_WindowInfo intoThe3D = {};
	intoThe3D.typeID = APIWind_3DModelID;
	Api::ChangeWindow (&intoThe3D);

	// The renovation filter after the window and before the rebuild: it is
	// the 3D window's to show, and the rebuild is what takes it in. Put back
	// before the window is, as the objects unwind in reverse.
	GS::UniString filterName;
	GS::Optional<RenovationFilterShown> filter;
	if (!filterText.IsEmpty ()) {
		GSErrCode filterErr = NoError;
		filter.New (APIGuidFromString (filterText.ToCStr ().Get ()), filterName, filterErr);
		if (filterErr != NoError) {
			return Failed (
				"Could not show the renovation filter '" + filterText + "' in the 3D window, "
				"so the model would be read under whichever one it had. Check the filter "
				"is in this project's Renovation palette.",
				filterErr);
		}
	}

	// Rebuilt, not trusted. Archicad keeps the 3D model it last built, and
	// a layer shown through the API since -- which is how every study shows
	// what it exports -- does not mark it stale: on Archicad 30 the export
	// held 4 elements of the 1,199 shown until the window was rebuilt
	// (17 October 2026). Not fatal when refused: the model as it stands is
	// still exported, and its count says what it held.
	Api::RebuildFrontWindow (true);

	// The sight second, and this is the whole of why the first live run
	// returned nothing.
	//
	// `ACAPI_3D_GetNum` does not read "the 3D model"; it reads whichever
	// *sight* is currently selected, and an add-on starts with none. Measured
	// on Silverwater, 17 September 2026: with the 3D window converted and in
	// front, the body count came back 0 and the command wrote a 48-byte file
	// and called it success. Nothing about that reads as "you did not select
	// a sight".
	void* sight = nullptr;
	if (Api::GetCurrentWindowSight (&sight) != NoError || sight == nullptr) {
		return Failed (
			"Could not reach the 3D window's model. Open the 3D window so Archicad "
			"generates the model, then run this again.",
			APIERR_GENERAL);
	}
	// Two arguments: the sight to switch to, and the one being left. The
	// previous sight is handed back so it can be restored, and it is --
	// leaving an add-on's choice of sight selected would change what every
	// later 3D call in the session reads.
	void* previous = nullptr;
	Api::SelectSight (sight, &previous);

	Int32 bodyCount = 0;
	GSErrCode err = Api::Get3DCount (API_BodyID, &bodyCount);
	if (err != NoError) {
		return Failed ("Could not read the 3D model. Generate the 3D view and try again.", err);
	}

	// An empty model is refused rather than written. It can be honest -- every
	// layer hidden is a real state -- but the likelier cause by far is that the
	// 3D model has not been generated, and a 48-byte file reported as a
	// success is the shape of failure this project keeps meeting: the run says
	// it worked, the study measures nothing, and nothing says which happened.
	if (bodyCount == 0) {
		return Failed (
			"The 3D model holds no geometry. Open the 3D window so Archicad generates "
			"it -- and check the layers the study needs are switched on -- then run "
			"this again.",
			APIERR_GENERAL);
	}

	const std::map<short, GS::UniString> storeys = StoreyNames ();
	LayerNames layers;

	// Bodies are grouped back onto the element they were converted from: one
	// element is commonly several bodies, and the analysis selects by element
	// -- a layer, an element id prefix -- not by body.
	std::map<API_Guid, Triangles> byElement;
	std::map<API_Guid, API_Elem_Head> heads;
	FaceCounts faces;
	SurfaceTransparency surfaces;

	for (Int32 index = 1; index <= bodyCount; ++index) {
		API_Component3D body = {};
		body.header.typeID = API_BodyID;
		body.header.index = index;
		if (Api::Get3DComponent (&body) != NoError) {
			continue;
		}
		const API_Guid owner = body.body.parent.guid;
		if (owner == APINULLGuid) {
			continue;
		}
		heads[owner] = body.body.parent;
		AddBody (index, byElement[owner], faces, withTransparency ? &surfaces : nullptr,
				 GlassIsEnvelope (body.body.parent.type));
	}

	Writer out;
	out.Bytes (MAGIC, 8);
	out.U32 (withTransparency ? FORMAT_VERSION_WITH_TRANSPARENCY : FORMAT_VERSION);

	// Where the project says it is. Read here rather than left to the Python
	// side so the file is self-contained: a model and the sun positions cast
	// against it must come from one statement of where north is.
	API_PlaceInfo place = {};
	if (Api::GetPlaceSets (&place) != NoError) {
		place = {};
	}
	out.F64 (place.latitude);
	out.F64 (place.longitude);
	// The bearing of the model's **+Y axis**, which is what
	// `core.orientation.SiteOrientation.true_north_bearing_deg` means -- its
	// own banner calls it "true north bearing of model +Y". Archicad's
	// `place.north` is not that: on Silverwater it is 23.548 degrees while the
	// project's +Y stands at 293.548, and `cli._frame_turn` already converts
	// between them with this same 270 offset.
	//
	// Writing the raw field would have rotated every sun vector by 270
	// degrees. The drawing would have failed loudly -- the plan fit would be
	// out by a quarter turn -- but the *numbers* would have been wrong
	// quietly, which is the half nobody checks.
	out.F64 (std::fmod (270.0 + place.north * 180.0 / PI, 360.0));
	out.F64 (place.altitude);
	out.U32 (static_cast<UInt32> (byElement.size ()));

	UInt32 triangleTotal = 0;
	Int32 transparentTotal = 0;
	for (const auto& entry : byElement) {
		const API_Elem_Head& head = heads[entry.first];
		const Triangles& triangles = entry.second;

		out.Text (APIGuidToString (entry.first));
		out.Text (layers.Of (head.layer));
		out.Text (IfcClassOf (head.type));

		// The element id, which is what an --shadow-source "LABEL=prefix"
		// rule matches on.
		GS::UniString identifier;
		Api::GetElementInfoString (const_cast<API_Guid*> (&entry.first), &identifier);
		out.Text (identifier);

		// The Zone's own name, beside the element ID, exactly as Archicad's IFC
		// export separates Name from LongName.
		out.Text (ZoneNameOf (entry.first, head.type));

		const auto storey = storeys.find (head.floorInd);
		out.Text (storey == storeys.end () ? GS::UniString () : storey->second);

		out.U32 (triangles.Count ());
		triangleTotal += triangles.Count ();
		if (!triangles.xyz.empty ()) {
			out.Bytes (triangles.xyz.data (), triangles.xyz.size () * sizeof (float));
		}
		if (withTransparency && !triangles.transparency.empty ()) {
			out.Bytes (triangles.transparency.data (), triangles.transparency.size ());
			for (const UInt8 percent : triangles.transparency) {
				transparentTotal += percent > 0 ? 1 : 0;
			}
		}
	}

	if (previous != nullptr) {
		void* ignored = nullptr;
		Api::SelectSight (previous, &ignored);
	}

	if (!out.Save (path)) {
		return Failed ("Could not write the model file. Check the path is writable.", APIERR_NOACCESSRIGHT);
	}

	GS::ObjectState answer;
	answer.Add ("success", true);
	answer.Add ("path", path);
	answer.Add ("elements", static_cast<Int32> (byElement.size ()));
	answer.Add ("triangles", static_cast<Int32> (triangleTotal));
	answer.Add ("bytes", static_cast<Int32> (out.Size ()));
	// Said, because a run that found no Zones needs to know whether they were
	// switched on for it or were there already.
	answer.Add ("zonesWereShown", zones.WasAlreadyShown ());
	if (!filterName.IsEmpty ()) {
		answer.Add ("renovationFilter", filterName);
	}
	if (withTransparency) {
		answer.Add ("transparentTriangles", transparentTotal);
	}
	// How the faces were made. `triangulationFailed` and `areaMismatch` are
	// the two that say a face in the file is not the face in the model.
	answer.Add ("polygons", faces.polygons);
	answer.Add ("polygonsWithHoles", faces.withHoles);
	answer.Add ("polygonsConcave", faces.concave);
	answer.Add ("triangulated", faces.triangulated);
	answer.Add ("triangulationFailed", faces.failed);
	answer.Add ("areaMismatch", faces.areaMismatch);
	return answer;
}

}		// namespace Loriini
