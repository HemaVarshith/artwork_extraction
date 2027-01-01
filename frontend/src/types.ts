export type Dimensions = {
    original: string | null;
    height: string | null;
    width: string | null;
    depth: string | null;
    unit: string | null;
};

export type WebsiteFieldStatus =
    | "matched"
    | "possible_match"
    | "different"
    | "unavailable";

export type WebsiteComparisonRecordStatus =
    | "matched"
    | "mismatched"
    | "missing_from_website"
    | "missing_from_pdf";

export type WebsiteFieldComparison = {
    field: string;
    label: string;
    status: WebsiteFieldStatus;
    pdf_value: string | null;
    website_value: string | null;
};

export type WebsiteArtworkComparison = {
    status: "matched" | "mismatched" | "missing_from_website";
    match_score: number;
    website_artwork_id: string | null;
    website_artwork_title: string | null;
    website_artist_name: string | null;
    matched_fields: string[];
    mismatched_fields: string[];
    unavailable_fields: string[];
    field_comparisons: WebsiteFieldComparison[];
};

export type WebsiteArtwork = {
    id: string;
    external_id: string | null;
    inventory_code: string | null;
    artist_name: string | null;
    artwork_title: string | null;
    medium: string | null;
    dimensions: Dimensions;
    year_created: string | null;
    price: string | null;
    currency: string | null;
    signed: string | null;
    image_url: string | null;
    extra_metadata?: Record<string, unknown>;
};

export type Artwork = {
    id: string;
    artist_name: string | null;
    artwork_title: string | null;
    medium: string | null;
    dimensions: Dimensions;
    year_created: string | null;
    signed: string | null;
    price: string | null;
    currency: string | null;
    primary_image: string | null;
    installation_images: string[];
    detail_images: string[];
    page_numbers: number[];
    confidence: number;
    verification_status: string;
    missing_fields: string[];
    raw_text?: string;
    extra_metadata?: Record<string, unknown>;
    api_comparison?: WebsiteArtworkComparison;
};

export type WebsiteComparisonItem = {
    comparison_id: string;
    status: WebsiteComparisonRecordStatus;
    match_score: number;
    pdf_artwork_id: string | null;
    website_artwork_id: string | null;
    pdf_artwork: Artwork | null;
    website_artwork: WebsiteArtwork | null;
    matched_fields: string[];
    mismatched_fields: string[];
    unavailable_fields: string[];
    field_comparisons: WebsiteFieldComparison[];
};

export type WebsiteComparisonSummary = {
    total_pdf_artworks: number;
    total_website_artworks: number;
    matched_count: number;
    mismatched_count: number;
    missing_from_website_count: number;
    missing_from_pdf_count: number;
};

export type WebsiteComparisonResponse = {
    pdf_id: string;
    event_id: string | null;
    venue_id: string | null;
    summary: WebsiteComparisonSummary;
    comparisons: WebsiteComparisonItem[];
    website_artworks: WebsiteArtwork[];
    artworks: Artwork[];
};

export type WebsiteApiStatus = {
    configured: boolean;
    api_url_configured: boolean;
    api_key_configured: boolean;
    auth_type: string;
    method: string;
};

export type WebsiteConnectionTestResponse = {
    connected: boolean;
    status_code: number | null;
    message: string;
    endpoint_configured: boolean;
    api_key_configured: boolean;
};

export type WebsiteFetchResponse = {
    event_id: string | null;
    venue_id: string | null;
    limit: number;
    offset: number;
    total_fetched: number;
    pages_fetched: number;
    artworks: WebsiteArtwork[];
};

export type PageInfo = {
    page_number: number;
    page_type: string;
    text_length: number;
    is_scanned: boolean;
    image_count: number;
    classification_reasons: string[];
};

export type Extraction = {
    pdf_id: string;
    status: string;
    artwork_count: number;
    artworks: Artwork[];
    pages: PageInfo[];
    images: {
        url: string;
        page_number: number;
        kind: string;
        width: number;
        height: number;
    }[];
    warnings: string[];
};

export type GmailStatus = {
    credentials_configured: boolean;
    token_present: boolean;
    connected: boolean;
    email_address: string | null;
    scopes: string[];
    error: string | null;
};

export type GmailAttachment = {
    attachment_id: string;
    part_id: string;
    filename: string;
    mime_type: string;
    size: number;
    inline: boolean;
};

export type GmailMessage = {
    message_id: string;
    thread_id: string | null;
    subject: string;
    from: string;
    date: string;
    snippet: string;
    attachments: GmailAttachment[];
    pdf_count: number;
    exact_subject_match: boolean;
    match_score: number;
};

export type GmailSearchResponse = {
    query: string;
    searched_subject: string;
    match_count: number;
    exact_match_count: number;
    is_duplicate: boolean;
    messages: GmailMessage[];
};

export type GmailImportResponse = {
    pdf_id: string;
    filename: string;
    page_count: number;
    size: number;
    status: string;
    source: string;
    message_id: string;
    subject: string;
};